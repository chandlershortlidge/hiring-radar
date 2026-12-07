// The browser's fit logic gives the answers in tests/fixtures/fit_cases.json (HIR-435).
// tests/test_fit_cases.py checks app/fit.py against the same file, so a change to fit,
// gates or ranking here fails until the Python side (the match_profile MCP tool) agrees.
//
// The file's profiles are in the shape saved before HIR-668 (one seniority, German yes/no),
// which is still the shape app/fit.py takes. Here each goes through toCurrent, the
// conversion an old saved profile gets in this browser, so these cases also show that a
// converted profile gets exactly the answers the old one did.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { fit, gates, haveSkills, isMatch, jobSeniority, metSkills, rankJobs, recentJobs, seenLately, skillParents, withParents, FIT_DAYS, SEEN_DAYS, toCurrent } from "./profile.js";

const CASES = JSON.parse(readFileSync(new URL("../../tests/fixtures/fit_cases.json", import.meta.url), "utf8"));
const byId = Object.fromEntries(CASES.jobs.map((j) => [String(j.id), j]));
const now = Date.parse(CASES.now);

// Scores to 1e-12; everything else exactly.
function same(got, want) {
  for (const k of Object.keys(want)) {
    if (typeof want[k] === "number" && !Number.isInteger(want[k])) expect(got[k]).toBeCloseTo(want[k], 12);
    else expect(got[k]).toEqual(want[k]);
  }
  expect(Object.keys(got).sort()).toEqual(Object.keys(want).sort());
}

describe("the shared fit cases", () => {
  it("are the ones the Python port is checked against", () => {
    expect(CASES.jobs.length).toBeGreaterThanOrEqual(20);
    expect(CASES.fit_days).toBe(FIT_DAYS);
  });

  it("give each job's level and which jobs are recent", () => {
    expect(Object.fromEntries(CASES.jobs.map((j) => [String(j.id), jobSeniority(j)]))).toEqual(CASES.job_seniority);
    expect(recentJobs(CASES.jobs, now).map((j) => j.id)).toEqual(CASES.recent);
  });

  // HIR-569: a job not seen listed for over a week is left out of Best fit.
  it("keep only the jobs seen listed in the last week", () => {
    expect(CASES.seen_lately.seen_days).toBe(SEEN_DAYS);
    expect(seenLately(CASES.seen_lately.jobs, now).map((j) => j.id)).toEqual(CASES.seen_lately.kept);
  });

  for (const [name, want] of Object.entries(CASES.expected)) {
    const profile = toCurrent(CASES.profiles[name]);
    describe(name, () => {
      it("scores every job the same", () => {
        for (const [id, f] of Object.entries(want.fit)) same(fit(profile, byId[id], CASES.demand), f);
        for (const [id, m] of Object.entries(want.fit_without_demand_missing)) expect(fit(profile, byId[id]).missing).toEqual(m);
      });

      it("gates and meets the same skills", () => {
        for (const id of Object.keys(byId)) {
          expect(gates(profile, byId[id])).toEqual(want.gates[id]);
          expect([...metSkills(profile, byId[id])].sort()).toEqual(want.met_skills[id]);
        }
      });

      it("ranks in the same order and counts the same matches", () => {
        expect(rankJobs(profile, CASES.jobs, CASES.demand).map((j) => j.id)).toEqual(want.order);
        expect(rankJobs(profile, recentJobs(CASES.jobs, now), CASES.demand).map((j) => j.id)).toEqual(want.order_recent);
        expect(CASES.jobs.filter((j) => isMatch(profile, j)).map((j) => j.id)).toEqual(want.matches);
      });
    });
  }
});

// HIR-660: AWS meets Cloud, PostgreSQL meets SQL, Machine Learning meets AI/ML, and Cloud is
// not counted again next to "AWS or Azure". tests/test_fit_cases.py checks Python on the same.
describe("skills the profile has under another name", () => {
  const another = CASES.under_another_name;
  const jobs = Object.fromEntries(another.jobs.map((j) => [String(j.id), j]));

  for (const [name, want] of Object.entries(another.expected)) {
    it(`give ${name} the same answers as the Python port`, () => {
      for (const [id, f] of Object.entries(want.fit)) {
        same(fit(another.profiles[name], jobs[id]), f);
        expect([...metSkills(another.profiles[name], jobs[id])].sort()).toEqual(want.met_skills[id]);
      }
    });
  }

  it("Simon-Kucher: AWS meets Cloud, and Cloud is not a second requirement", () => {
    const f = fit(another.profiles.daniel, jobs["101"]);
    expect(f.missing).toEqual(["llms"]);
    expect(f.total).toBe(3);
    expect(fit(another.profiles.lena, jobs["101"]).missing).toEqual(["llms", ["aws", "azure"]]);
  });

  it("PTA: PostgreSQL meets SQL", () => {
    expect(fit(another.profiles.daniel, jobs["102"]).missing).toEqual([]);
  });

  it("Reply: Machine Learning meets AI/ML", () => {
    expect(fit(another.profiles.lena, jobs["103"]).missing).toEqual([]);
  });

  it("read the hierarchy from the skill list the browser loads", () => {
    const list = JSON.parse(readFileSync(new URL("../../taxonomy/skills.json", import.meta.url), "utf8"));
    const parents = skillParents(list.skills);
    for (const [id, above] of Object.entries(another.profiles.daniel.parents)) expect(parents[id]).toEqual(above);
    const saved = { skills: ["aws", "vertex-ai"] };
    const seen = withParents(saved, list.skills);
    expect(saved.parents).toBeUndefined();
    // Parents of parents count too: Vertex AI → GCP → Cloud.
    expect([...haveSkills(seen)].sort()).toEqual(["aws", "cloud", "gcp", "vertex-ai"]);
    expect([...haveSkills(saved)].sort()).toEqual(["aws", "vertex-ai"]);
  });

  it("fold only a direct parent of every member: LLMs next to LangChain or LlamaIndex stays an ask", () => {
    const parents = { langchain: ["llm-orchestration"], llamaindex: ["llm-orchestration"], "llm-orchestration": ["llms"] };
    const j = { required_skills: ["llms", "langchain", "llamaindex"], required_groups: [["langchain", "llamaindex"]] };
    const f = fit({ skills: ["llms"], parents }, j);
    expect(f.total).toBe(2);
    expect(f.missing).toEqual([["langchain", "llamaindex"]]);
  });
});
