// The "what does this mean for me" profile. Lives in this browser (localStorage); the
// server never sees it, unless the visitor signs in: then each save is also sent to their
// account and the account's copy is written back here (HIR-563, accountSync.js, account.js). Shape (HIR-668, spec §7a):
//   { role, seniority: [junior | mid | senior] (any that fit; empty = any level),
//     languages: [language name] (as on a CV: "English", "German"; no levels),
//     degree: '' | bachelor | master | phd, degree_field: free text ("Journalism"),
//     production: bool (has shipped to production), skills: [skill_id] }.
// A profile saved before HIR-668 (one seniority, a yes/no on professional German, no
// degree field) is converted the first time it is read: see `toCurrent`.
//
// Also the one place that answers "how well does this job fit me?": `gates`, `fit` and
// `rankJobs` are pure functions over a profile and a job as the API returns it, so the
// row badge, the ranking, alerts (HIR-19) and the Advisor all get the same answer. They
// fetch nothing, store nothing and do not reach the network; ranking has to happen here
// because the server is never told the profile.
//
// What they do NOT do: weight rare skills above common ones, estimate what a missing
// skill costs to learn, or look at proficiency (HIR-59). A gate is a yes/no on what the
// posting insists on; the score a badge shows is a plain ratio, and the score jobs are
// *ordered* by is the Wilson lower bound of that ratio taken against a floor of
// SKILL_FLOOR required skills, so both thin evidence and a thin posting sort lower.
import { useCallback, useEffect, useState } from "react";
import { DEGREE_RANK } from "./format.js";
import { SYNCED, pushProfile } from "./accountSync.js";
import { typedLanguages } from "./languages.js";

// The profile is stored under KEY. OLD_KEY is where a profile saved before HIR-668 sits:
// the first read converts it and stores the result under KEY, and leaves OLD_KEY as it
// was, so rolling the site back finds the old profile intact. Saving or clearing the
// profile removes OLD_KEY, so a cleared profile cannot come back from it.
const KEY = "hiring-radar.profile.v2";
const OLD_KEY = "hiring-radar.profile.v1";
export const LEVELS = ["junior", "mid", "senior"];
export const EMPTY = { role: "AI engineer", seniority: [], languages: [], degree: "", degree_field: "", production: false, skills: [] };

const strings = (xs) => (Array.isArray(xs) ? xs.filter((x) => typeof x === "string" && x.trim()).map((x) => x.trim()) : []);

// Any stored profile, old or new, in the current shape. Pure; never throws on a stored
// value it does not expect, it falls back to EMPTY's value for that field. Nothing stored
// is dropped: a level outside LEVELS is kept, as the old check kept it. The old shape
// converts as the ticket says: one seniority becomes a one-item list ("" becomes the
// empty list, still "any level"); professional German yes becomes [English, German] and
// no (or missing) becomes [English]; the degree keeps its level with an empty field;
// production is unchanged. A profile already in the current shape comes back as it is.
export function toCurrent(p) {
  if (!p || typeof p !== "object") return null;
  const { german, ...rest } = p;
  const seniority = Array.isArray(p.seniority) ? strings(p.seniority) : strings([p.seniority]);
  const languages = Array.isArray(p.languages) ? strings(p.languages) : german === true ? ["English", "German"] : ["English"];
  return {
    ...EMPTY, ...rest, seniority, languages,
    degree: typeof p.degree === "string" ? p.degree : "",
    degree_field: typeof p.degree_field === "string" ? p.degree_field : "",
    production: Boolean(p.production),
    skills: strings(p.skills),
  };
}

const read = (key) => { const raw = localStorage.getItem(key); return raw ? JSON.parse(raw) : null; };

// The saved profile in the current shape, or null. Converts an old one once (above).
export function loadProfile() {
  try {
    const current = read(KEY);
    if (current) return toCurrent(current);
    const old = toCurrent(read(OLD_KEY));
    if (old) localStorage.setItem(KEY, JSON.stringify(old));   // converted once
    return old;
  } catch { return null; }
}

// Save the profile, or clear it with null. Either way the old slot goes.
export function storeProfile(p) {
  try {
    if (p) localStorage.setItem(KEY, JSON.stringify(p)); else localStorage.removeItem(KEY);
    localStorage.removeItem(OLD_KEY);
  } catch {}
}

export function useProfile() {
  const [profile, setProfile] = useState(() => loadProfile());
  const save = useCallback((p) => {
    setProfile(p);
    storeProfile(p);
    pushProfile(p); // signed in: the account keeps it too (HIR-563); otherwise nothing is sent
  }, []);
  useEffect(() => {
    const onStorage = (e) => { if (e.key === KEY || e.key === OLD_KEY) setProfile(loadProfile()); };
    const onSynced = () => setProfile(loadProfile()); // the account's copy was written here
    window.addEventListener("storage", onStorage);
    window.addEventListener(SYNCED, onSynced);
    return () => { window.removeEventListener("storage", onStorage); window.removeEventListener(SYNCED, onSynced); };
  }, []);
  return [profile, save];
}

// The job family the page opens on for a profile's role (HIR-671, spec §7: "AI Engineer in
// Berlin" starts on the profile's role). Postings with "scientist" in the title other than
// data scientists are filed under Research, so an applied scientist starts there. "Other"
// and an empty role have no family: the page keeps its own default.
const ROLE_FAMILY = { "ai engineer": "ai-engineer", "ml engineer": "ml-engineer", "data scientist": "data-scientist", "llm / applied scientist": "research" };
export const roleFamily = (role) => ROLE_FAMILY[(role || "").trim().toLowerCase()] || null;

// --- fit --------------------------------------------------------------------------------

// The hard asks a profile can fail. A gate is only a gate when the posting *insists*:
// "nice to have" never gates, and a job that names no level — in the body or the title —
// never gates on seniority (plenty of postings simply don't say). Order matters: it is the
// order a row names the reason in, so the most concrete ask comes first.
export const GATES = ["german", "production", "degree", "seniority"];

// Level words a title can carry. Whole words only, so "Internal Tools" is not an
// internship and "Leading" is not a Lead. These are the words HIR-113 lists and nothing
// more: the list is deliberately short, because a wrong guess here hides a job.
const SENIOR_TITLE = /\b(senior|staff|principal|lead|head)\b/i;
const JUNIOR_TITLE = /\b(junior|werkstudent|working student|intern)\b/i;

// The level a job names: the extractor's stored level when it found one, otherwise the
// title's own word. Returns null when nothing names a level, and also when the title names
// both ("Junior Lead") — ambiguous is as good as silent, and a null level never gates.
//
// The stored level wins on purpose. It was read from the whole posting, where the title is
// one line; when the two disagree the body is the better evidence (HIR-113).
export function jobSeniority(job) {
  if (job.seniority) return job.seniority;
  const title = job.title || "";
  const senior = SENIOR_TITLE.test(title);
  const junior = JUNIOR_TITLE.test(title);
  if (senior === junior) return null;
  return senior ? "senior" : "junior";
}

// Does the profile list German among its languages? A language counts when any word of
// it is a name the CV reader knows for German, in any case: "German", "Deutsch",
// "German (C1)", "Deutsch (Muttersprache)", "Alemán". "+ Add a language" stores what the
// visitor typed, so the check has to read it as typed (HIR-841). An entry that says the
// visitor doesn't speak it or is a beginner ("No German", "German (A2)", "basic German")
// does not count, by the CV reader's own rule (HIR-960).
export const speaksGerman = (profile) =>
  (typeof profile?._german === "boolean"
    ? profile._german
    : strings(profile?.languages).some((l) => typedLanguages(l).includes("German")));

// The levels the profile is after; empty means any level.
const levels = (profile) => (Array.isArray(profile?.seniority) ? profile.seniority : []);

// Does this one hard ask rule the profile out? Pure; false whenever the ask is absent.
// German: the posting requires it and German is not in the profile's languages. Seniority:
// the job names a level and it is not one of the profile's levels (HIR-668). For a profile
// converted from the old shape both answer exactly as the old one-level, yes/no checks did.
export function fails(profile, job, gate) {
  if (!profile) return false;
  if (gate === "german") return job.german === "required" && !speaksGerman(profile);
  if (gate === "production") return job.production === "required" && !profile.production;
  if (gate === "degree") {
    const hard = job.degree_requirement === "required" && !job.degree_or_equivalent;
    return hard && DEGREE_RANK[profile.degree || ""] < DEGREE_RANK[job.degree];
  }
  if (gate === "seniority") {
    const level = jobSeniority(job);
    return Boolean(levels(profile).length && level && !levels(profile).includes(level));
  }
  return false;
}

// Every hard ask this job makes that the profile fails, in GATES order.
export const gates = (profile, job) => GATES.filter((g) => fails(profile, job, g));

// A job's required and nice-to-have skill ids, from either shape the API returns: a list
// row (`required_skills` / `nice_skills` / `required_groups`) or a job detail (`skills`
// with `requirement` and `alternative_group`). `groups` lists the required skills that are
// alternatives to each other — "Python, Go or Java" — as arrays of two or more ids; every
// id in them is also in `required` (HIR-251).
export function skillSides(job) {
  if (job.skills) {
    const required = job.skills.filter((s) => s.requirement === "required");
    const byGroup = new Map();
    for (const s of required) {
      if (s.alternative_group == null) continue;
      if (!byGroup.has(s.alternative_group)) byGroup.set(s.alternative_group, []);
      byGroup.get(s.alternative_group).push(s.skill_id);
    }
    return {
      required: required.map((s) => s.skill_id),
      nice: job.skills.filter((s) => s.requirement !== "required").map((s) => s.skill_id),
      groups: [...byGroup.entries()].sort((a, b) => a[0] - b[0]).map(([, ids]) => ids).filter((ids) => ids.length > 1),
    };
  }
  return { required: job.required_skills || [], nice: job.nice_skills || [], groups: job.required_groups || [] };
}

// --- skills the profile has under another name (HIR-660) -------------------------------

// The skill list files a specific skill under broader ones, its parents: AWS under Cloud,
// PostgreSQL under SQL, Machine Learning under AI/ML. `skills` is the list as
// /api/taxonomy returns it ([{ id, parents }]); the answer maps each id that has parents
// to them, as the list gives them.
export function skillParents(skills) {
  const out = {};
  for (const s of skills || []) if (s.parents?.length) out[s.id] = [...s.parents];
  return out;
}

// The profile as the match reads it: the same profile, carrying the skill list's parents
// plus non-enumerable precomputed `_have` (Set) and `_german` (boolean) so hot-path
// match loops never recompute the parent-graph DFS or language regexes per job.
export function withParents(profile, skills) {
  if (!profile) return profile;
  const out = { ...profile, parents: skillParents(skills) };
  Object.defineProperties(out, {
    _have: { value: _computeHave(out), enumerable: false },
    _german: {
      value: strings(out.languages).some((l) => typedLanguages(l).includes("German")),
      enumerable: false,
    },
  });
  return out;
}

function _computeHave(profile) {
  const have = new Set(profile?.skills || []);
  const parents = profile?.parents;
  if (!parents) return have;
  const stack = [...have];
  while (stack.length) {
    for (const p of parents[stack.pop()] || []) if (!have.has(p)) { have.add(p); stack.push(p); }
  }
  return have;
}

// The skills a profile counts as having: its own, and every skill above them, parents of
// parents included (Vertex AI → GCP → Cloud). A profile with AWS meets a job asking for Cloud.
export function haveSkills(profile) {
  if (profile?._have) return profile._have;
  return _computeHave(profile);
}

// Precompute Map<impliedSkillId, profileOwnSkills[]> once per profile for O(1) chip tooltips.
export function givesMap(profile) {
  const bySkill = new Map();
  if (!profile?.skills?.length) return bySkill;
  const parents = profile.parents;
  for (const own of profile.skills) {
    const reached = new Set([own]);
    if (parents) {
      const stack = [own];
      while (stack.length) {
        for (const p of parents[stack.pop()] || []) if (!reached.has(p)) { reached.add(p); stack.push(p); }
      }
    }
    for (const id of reached) {
      if (!bySkill.has(id)) bySkill.set(id, []);
      bySkill.get(id).push(own);
    }
  }
  return bySkill;
}

// The profile's own skills that make it count as having `id`: `id` itself if it is listed, and
// every listed skill that falls under it (AWS for Cloud). Taking these off is what un-ticks a
// chip; a chip ticked only through AWS would otherwise stay ticked after a tap (HIR-784).
export function skillsGiving(profile, id) {
  return (profile?.skills || []).filter((s) => haveSkills({ skills: [s], parents: profile.parents }).has(id));
}

// The saved profile with `id` taken off, together with the skills that give it (above), so the
// chip it came from goes back to "+". `profile` is the one the match reads, with parents.
export function dropSkill(saved, profile, id) {
  const off = new Set(skillsGiving(profile, id));
  return off.size ? { ...saved, skills: saved.skills.filter((s) => !off.has(s)) } : saved;
}

// What the match counts as one requirement each: a skill asked for on its own (an id), or a
// group of alternatives (an array of ids), met by any one member. A posting asking for
// "Python, Rust, Go or Java" and Docker has two requirements, not five (DECISIONS 2026-11-11).
//
// `parents` (from `skillParents`) folds away a lone skill that is a parent of every member
// of a group: "cloud platforms, e.g. Azure and AWS" is read as Cloud and the group "AWS or
// Azure", but it is one ask, and meeting the group meets Cloud, so it counts once (HIR-660).
// Only a direct parent: a posting asking for LLMs and for "LangChain or LlamaIndex" (two
// steps below LLMs) asks two things. Without `parents` nothing is folded.
export function requirementUnits(job, parents = null) {
  const { required, groups } = skillSides(job);
  const grouped = new Set(groups.flat());
  const implied = new Set();
  if (parents) {
    for (const g of groups) {
      const [first, ...rest] = g.map((id) => parents[id] || []);
      for (const p of first) if (rest.every((ps) => ps.includes(p))) implied.add(p);
    }
  }
  return [...required.filter((id) => !grouped.has(id) && !implied.has(id)), ...groups];
}

const unitMet = (unit, have) => (Array.isArray(unit) ? unit.some((id) => have.has(id)) : have.has(unit));
// A group is as asked-for as its most asked-for member; ties break on its first id.
const unitDemand = (unit, demand) => (Array.isArray(unit) ? Math.max(...unit.map((id) => demand[id] || 0)) : demand[unit] || 0);
const unitKey = (unit) => (Array.isArray(unit) ? unit[0] : unit);

// The required skill ids that need no learning: the ones the profile has, plus every member
// of a group the profile meets through another member. The detail view marks the rest missing.
export function metSkills(profile, job) {
  const have = haveSkills(profile);
  const { required, groups } = skillSides(job);
  const met = new Set(required.filter((id) => have.has(id)));
  for (const g of groups) if (unitMet(g, have)) g.forEach((id) => met.add(id));
  return met;
}

// z for a 95% one-sided-ish normal interval. The number only has to be the same everywhere
// the ranking is computed; 1.96 is the conventional choice and the one PatternAI's eval
// rates already use, so the two read the same way.
const Z = 1.96;

// Where "too little was listed to read as a percentage" ends. A job listing fewer than
// this is scored as though it had listed this many and failed the rest, so "2/2" is judged
// as 2 out of 4: two required skills is usually what the extractor found, not what the
// posting asks. It is one number on purpose — the same threshold decides what the badge
// shows and what the ranking divides by, so a row never reads 100% while being held back
// with nothing on screen to say why (HIR-154).
//
// 4, meaning "few skills" is 3 or fewer (HIR-161, Chandler's call). It was 7, the measured
// median required-skill count, until a job listing 6 skills reading "6/6 · few skills
// listed" turned out to be the bug rather than an accepted side effect: six is a normal
// list. A constant, not a median recomputed per request — that would score the same job
// differently on page 1 and page 2. See DECISIONS.md: 4 is below the 5-to-8 band HIR-154
// measured, and the undo is restoring this to 7.
export const SKILL_FLOOR = 4;

// Is this job's required list too thin to read as a percentage — 3 or fewer asks? False
// for a job with no required skills at all: that is "unknown", and `score` is already null
// there.
export const thinlyListed = (total) => total > 0 && total < SKILL_FLOOR;

// The Wilson score interval's lower bound for `covered` successes out of `total`. Shrinks
// a ratio towards 0 by however little evidence stands behind it: 2/2 lands at 0.34 and
// 10/14 at 0.45, so the better-evidenced job sorts first. Returns null for total = 0,
// which is "unknown", not "no fit". The bound is in [0, 1] for any 0 <= covered <= total.
//
// Nothing covered is answered as exactly 0 rather than computed. The formula gives 0 there
// too, but as the difference of two equal numbers, and floating point returned -3e-17 for
// 0 of 5 and +2e-17 for 0 of 11 (HIR-333). The ranking compares these scores, so jobs the
// profile covers none of were ordered by that noise instead of tying.
export function wilsonLower(covered, total, z = Z) {
  if (!total) return null;
  if (covered <= 0) return 0;
  const p = covered / total;
  const z2 = z * z;
  const centre = p + z2 / (2 * total);
  const spread = z * Math.sqrt((p * (1 - p)) / total + z2 / (4 * total * total));
  return (centre - spread) / (1 + z2 / total);
}

// How well a job fits a profile. Returns null without a profile, otherwise
//   { score, rank_score, covered, total, thin, missing, gated_by }
// where `total` is the job's required-skill count, `covered` how many of them the profile
// has, `score` their ratio (null when the job has no required skills at all — a fragment
// or a legacy import — because 0/0 is "unknown", not "no fit"), `missing` the required
// skill ids the profile lacks, most-asked-for first — a group of alternatives counts as one
// requirement and appears in `missing` as an array of its ids (HIR-251) — and `gated_by` the first hard ask the
// profile fails, or null. A gate does not change the score: it says the score is moot.
//
// `rank_score` is what *orders* jobs: the Wilson lower bound of covered over
// max(total, SKILL_FLOOR) (null alongside a null `score`). `score` is what a badge
// *shows*. They differ on purpose — a 2/2 job has covered every skill it names, so its
// ratio really is 1, but it is scored as 2 out of 7 and sorts below a 5/8 one, because a
// posting that names two required skills has not told us enough to call it a match
// (HIR-113, tightened by HIR-154). Anything that ranks jobs — the list, alerts (HIR-19),
// the Advisor — sorts on `rank_score` so they all agree.
//
// `thin` says the job named fewer required skills than a posting normally does. It is why
// the pill prints the ranking ratio rather than `score` and never says "full match": at
// this end of the scale the ratio is a fact about the extraction, not about the fit.
//
// `demand` maps a skill id to how many jobs ask for it, and only orders `missing`. Without
// it the ids keep the order they arrived in, so the result stays deterministic either way.
export function fit(profile, job, demand = null) {
  if (!profile) return null;
  const required = requirementUnits(job, profile.parents);
  const have = haveSkills(profile);
  const missing = required.filter((unit) => !unitMet(unit, have));
  if (demand) {
    missing.sort((a, b) => {
      const ka = unitKey(a), kb = unitKey(b);
      return unitDemand(b, demand) - unitDemand(a, demand) || (ka < kb ? -1 : ka > kb ? 1 : 0);
    });
  }
  const covered = required.length - missing.length;
  return {
    score: required.length ? covered / required.length : null,
    rank_score: required.length ? wilsonLower(covered, Math.max(required.length, SKILL_FLOOR)) : null,
    covered,
    total: required.length,
    thin: thinlyListed(required.length),
    missing,
    gated_by: gates(profile, job)[0] || null,
  };
}

// A covered nice-to-have is worth a quarter of a covered required one.
const NICE_WEIGHT = 0.25;

// Sortable fit, lower sorts earlier: gated-out jobs last, then jobs with no required
// skills to judge, then the confidence-bounded score, and only then nice-to-have coverage.
//
// Nice-to-haves are a *separate, lower* term rather than part of the score, because the
// issue asks them to break ties and nothing more. Folded into one number they do more
// than that: a job asking two required skills you half cover, plus two nice-to-haves you
// have, would read 0.75 and outrank a job you cover 3 of 5 of — a worse fit shown first.
// So the ratio decides, and this only separates jobs the ratio leaves equal.
function sortKey(profile, job, f) {
  const { nice } = skillSides(job);
  const have = haveSkills(profile);
  const coveredNice = nice.filter((id) => have.has(id)).length;
  const bonus = f.total ? (NICE_WEIGHT * coveredNice) / f.total : 0;
  return [f.gated_by ? 1 : 0, f.total ? 0 : 1, -(f.rank_score || 0), -bonus];
}

// Best fit first, over jobs already fetched and filtered. Stable: jobs that tie keep the
// order they came in (the server's newest-first), so the ranking is reproducible. Returns
// a new array and never mutates its input; without a profile it returns the jobs unchanged.
export function rankJobs(profile, jobs, demand = null) {
  if (!profile) return jobs;
  const keyed = jobs.map((job, i) => ({ job, i, key: sortKey(profile, job, fit(profile, job, demand)) }));
  keyed.sort((a, b) => {
    for (let k = 0; k < a.key.length; k++) if (a.key[k] !== b.key[k]) return a.key[k] - b.key[k];
    return a.i - b.i;
  });
  return keyed.map((x) => x.job);
}

// --- Best match: the city page's order (HIR-604, docs/city-page-ux-spec.md §8a) ---------

// What the match pill shows and the list sorts by: the plain ratio for a normally listed
// job, and for a thinly listed one (SKILL_FLOOR above) the ratio taken against the floor,
// so "2 of 2" is read as 2 of 4 and sorts like a half match. Null when there is nothing
// to score (no profile, no required skills, nothing covered): then the row shows no pill.
export function matchKey(cov) {
  if (!cov || !cov.total || !cov.covered) return null;
  return cov.covered / Math.max(cov.total, SKILL_FLOOR);
}

// What the pill and the match box print (Chandler, 4 Dec): the plain share of required
// skills covered, so "2 of 2" reads 100%. Only the order uses the floor (matchKey above):
// a thinly listed job still sorts like a half match, but is never shown as one.
export function matchShare(cov) {
  if (!cov || !cov.total || !cov.covered) return null;
  return cov.covered / cov.total;
}

// Below this the pill says "Low match" and the match box "Low" instead of a number
// (HIR-626, spec §2, §3): a weak overlap reads as weak, not as a precise small percentage.
// Chandler set 30% "for now". Under it the row's pill also turns its words quiet grey (HIR-738).
export const LOW_MATCH = 0.3;

// The whole-number percentage the pill and the match box print for a key, or null when
// it is under LOW_MATCH — compared after rounding, so a job printed as "30%" is never
// also called low. Never 0: a key is only ever given for at least one covered skill.
export function matchPct(key) {
  if (key === null || key === undefined) return null;
  const pct = Math.max(1, Math.round(key * 100));
  return pct < Math.round(LOW_MATCH * 100) ? null : pct;
}

// Best match, as the spec orders it: by the number printed on the pill, descending, ties
// newest first, and the jobs with no pill (nothing covered, no required skills, or not
// read yet) last, newest first. Since HIR-741 the pill's number is the whole rule: a
// thinly listed posting is no longer pushed down (Chandler, 10 Dec: people expect the
// numbers to go down the page), so "100%" from 2 of 2 sits with the other 100s.
// No exception for a hard ask the profile fails (German, degree, production, level): a
// flagged 93% sits above an unflagged 73%, and the row's tag does the marking. Stable:
// jobs that still tie keep the order they came in. Returns a new array; without a
// profile the jobs are returned as they are.
// The whole-number percentage a match share prints as, Low match included (the pill hides
// numbers under 30% but they still order the rows). Never 0.
export const pillNumber = (share) => Math.max(1, Math.round(share * 100));

// Fast coverage count for orderByMatch and isMatch (skips unused wilsonLower and gates).
function scoreCoverage(profile, job, have) {
  const required = requirementUnits(job, profile.parents);
  let covered = 0;
  for (let i = 0; i < required.length; i++) if (unitMet(required[i], have)) covered++;
  return { covered, total: required.length };
}

export function orderByMatch(profile, jobs, demand = null, read = (job) => job?.read !== false) {
  if (!profile) return jobs;
  const have = haveSkills(profile);
  const keyed = jobs.map((job, i) => {
    const share = read(job) ? matchShare(scoreCoverage(profile, job, have)) : null;
    const key = share === null ? null : pillNumber(share);
    return { job, i, pill: key === null ? 1 : 0, key: key || 0, seen: Date.parse(job.first_seen) || 0 };
  });
  keyed.sort((a, b) => a.pill - b.pill || b.key - a.key || b.seen - a.seen || a.i - b.i);
  return keyed.map((x) => x.job);
}

// --- Best fit only ranks recent jobs (HIR-391) ------------------------------------------

// How old a job may be and still be ranked by Best fit, in days since we first saw the
// posting. One number the menu label, the line under the list and the filter all read, so
// they cannot disagree. Why a limit at all: a great match first seen seven weeks ago is
// probably filled, and it used to sit at the top.
export const FIT_DAYS = 30;
const DAY_MS = 24 * 60 * 60 * 1000;

// The jobs first seen in the last `days` days, in the order given. `now` is the moment
// "last 30 days" is counted back from (milliseconds, as Date.now() gives); it is a
// parameter so a test can pin the day. A job first seen exactly `days` days ago is still
// in; one with a missing or unreadable date is out, since nothing shows it is recent.
// Returns a new array and never mutates its input. Does NOT rank: rankJobs does, on what
// this returns, so the ranking itself is unchanged and never scores a job it would drop.
export function recentJobs(jobs, now = Date.now(), days = FIT_DAYS) {
  return jobs.filter((job) => now - new Date(job.first_seen).getTime() <= days * DAY_MS);
}

// --- matches per city (HIR-16) ----------------------------------------------------------

// What "you match this job" means when jobs are *counted*: at least this share of the
// required skills, as the badge counts them. The ticket's own number.
export const MATCH_PCT = 70;

// Does the profile cover enough of this job's required skills to count it? False without
// a profile, for a job with no required skills (unknown, not a match) and for a thinly
// listed one: the row refuses to show a percentage there, so a count must not read "2/2"
// as 100% either. Skills only — a hard ask the profile fails does not change the answer,
// exactly as it does not change `score` (decisions/2026-11-17-hir-16).
// Whole numbers on both sides, so 7 of 10 is a match whatever floating point makes of 0.7.
export function isMatch(profile, job) {
  if (!profile) return false;
  const { covered, total } = scoreCoverage(profile, job, haveSkills(profile));
  return Boolean(total && !thinlyListed(total) && covered * 100 >= total * MATCH_PCT);
}

export function countMatches(profile, jobs) {
  if (!profile) return 0;
  const have = haveSkills(profile);
  let n = 0;
  for (let i = 0; i < jobs.length; i++) {
    const { covered, total } = scoreCoverage(profile, jobs[i], have);
    if (total && !thinlyListed(total) && covered * 100 >= total * MATCH_PCT) n++;
  }
  return n;
}
