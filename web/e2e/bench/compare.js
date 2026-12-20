// Compare what the browser showed for one known job with the answer written down for it
// (HIR-1007). Pure, so the unit tests (src/benchCompare.test.js) check it without a browser.
//
// Does: take a case's `expect` (testbench/cases/<id>/case.json) and what was seen on the
// job's page and in the job lists, and return one entry per thing that differs:
// { field, says }, where `says` is a plain sentence ("shows a salary of $150,000–180,000 per
// month; it should be $150k–180k per year").
// Does NOT: open a page, or decide whether a difference is a known bug (the spec does).
//
// `seen` is { state, title, company, cities, salary, seniority, language, required,
// nice_to_have, lists: [{ city, track, listed, pay }], jobIds, otherJobIds }:
//   state     "shown" (the job's page drew the job), "unread" (drawn, but "Not read yet"),
//             "gone" (the site says there is no such job) or "never stored"
//   salary    the Salary box's words, "$150k–180k per year", or null for "Not specified"
//   lists     one entry per city the job should be listed in: was its row there, and the
//             pay on the row (US jobs show pay on the row), or null
//   jobIds / otherJobIds   the stored jobs this case's posting, and the case it is compared
//             with, became

const quoted = (x) => `"${x}"`;
const list = (xs) => (xs.length ? xs.join(", ") : "nothing");
const sameSet = (a, b) => a.length === b.length && [...a].sort().join("\n") === [...b].sort().join("\n");
const paid = (x) => (x == null ? 'no salary ("Not specified")' : `a salary of ${x}`);

// The pay a list row shows for a salary: yearly pay drops its "per year" (web/src/jobFacts.js).
export const rowPay = (salary) => (salary == null ? null : salary.replace(/ per year$/, ""));

export function compare(expected, seen, trackNames = {}) {
  const out = [];
  const differs = (field, says) => out.push({ field, says });

  if (!expected.listed) {
    if (seen.state === "shown" || seen.state === "unread") differs("listed", `shows this job (as ${quoted(seen.title)}); it should not be on the site at all.`);
    return out;
  }
  if (seen.state === "never stored") return [{ field: "listed", says: "does not have this job at all: the collection turned the posting away." }];
  if (seen.state === "gone") return [{ field: "listed", says: "says there is no such job: it was stored but is hidden from visitors." }];
  if (seen.state === "unread") return [{ field: "read", says: 'shows this job as "Not read yet": its skills and facts are missing.' }];

  if (expected.title != null && seen.title !== expected.title) differs("title", `shows the title ${quoted(seen.title)}; it should be ${quoted(expected.title)}.`);
  if (expected.company != null && seen.company !== expected.company) differs("company", `shows the employer ${quoted(seen.company)}; it should be ${quoted(expected.company)}.`);
  if (expected.cities && !sameSet(expected.cities, seen.cities)) differs("cities", `lists this job in ${list(seen.cities)}; it should be in ${list(expected.cities)}.`);
  if ("salary" in expected && seen.salary !== expected.salary) differs("salary", `shows ${paid(seen.salary)}; it should show ${paid(expected.salary)}.`);
  if (expected.seniority != null && seen.seniority !== expected.seniority) differs("seniority", `shows the seniority ${quoted(seen.seniority)}; it should be ${quoted(expected.seniority)}.`);
  if (expected.language != null && seen.language !== expected.language) differs("language", `shows the language ${quoted(seen.language)}; it should be ${quoted(expected.language)}.`);
  if (expected.required && !sameSet(expected.required, seen.required)) differs("required", `shows as required: ${list(seen.required)}; it should be: ${list(expected.required)}.`);
  if (expected.nice_to_have && !sameSet(expected.nice_to_have, seen.nice_to_have)) differs("nice_to_have", `shows as nice to have: ${list(seen.nice_to_have)}; it should be: ${list(expected.nice_to_have)}.`);

  for (const l of seen.lists || []) {
    const where = `${l.city}'s ${trackNames[l.track] || l.track} job list`;
    if (!l.listed) { differs("track", `does not have this job in ${where}.`); continue; }
    if ("salary" in expected && l.us && l.pay !== rowPay(expected.salary)) {
      differs("salary", `shows ${l.pay == null ? "no pay" : `pay of ${l.pay}`} on this job's row in ${where}; it should show ${rowPay(expected.salary) == null ? "no pay" : rowPay(expected.salary)}.`);
    }
  }

  const mine = seen.jobIds || [];
  const theirs = seen.otherJobIds || [];
  if (mine.length > 1) differs("copies", `holds this one posting as ${mine.length} separate jobs.`);
  if (expected.same_job_as && !(mine.length === 1 && theirs.length === 1 && mine[0] === theirs[0])) {
    differs("copies", `shows this posting and its copy (${expected.same_job_as}) as two jobs; they are one job.`);
  }
  if (expected.separate_from && mine.some((id) => theirs.includes(id))) {
    differs("separate", `shows this job and a different role (${expected.separate_from}) as one job; they are two jobs.`);
  }
  // One sentence per field is enough: the row's pay repeats the box's.
  const first = new Map();
  for (const d of out) if (!first.has(d.field)) first.set(d.field, d);
  return [...first.values()];
}

// The verdict for one case. A case marked as a known open bug must still be wrong, and
// wrong in exactly the fields the bug explains: fixed, or broken some other way, both fail.
// Returns { ok, message }.
export function verdict(caseId, c, differences) {
  const says = differences.map((d) => `But the site ${d.says}`).join("\n");
  const wrong = [...new Set(differences.map((d) => d.field))].sort();
  if (!c.expected_to_fail) {
    return { ok: differences.length === 0, message: `${c.visitor_sees}\n\n${says}` };
  }
  const known = [...(c.wrong_today || [])].sort();
  if (!differences.length) {
    return {
      ok: false,
      message: `${c.expected_to_fail} looks fixed: this job now shows what it should.\n`
        + `Take "expected_to_fail" and "wrong_today" out of testbench/cases/${caseId}/case.json, so the bench guards the fix from now on.`,
    };
  }
  if (wrong.join() !== known.join()) {
    return {
      ok: false,
      message: `${c.visitor_sees}\n\nThis case is a known open bug (${c.expected_to_fail}) that makes it wrong in: ${list(known)}.\n`
        + `Now it is wrong in: ${list(wrong)}. That is something else.\n\n${says}`,
    };
  }
  return { ok: true, message: `known open bug ${c.expected_to_fail}: ${differences.map((d) => `the site ${d.says}`).join(" ")}` };
}
