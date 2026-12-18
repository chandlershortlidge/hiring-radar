// HIR-80: the related panel explains itself in one line; how its rows are chosen sits behind
// an info icon, which names both cut-offs the server applies.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import RelatedSkills, { METHOD } from "./RelatedSkills.jsx";

const data = { selected_count: 12, total: 102, skills: [{ skill_id: "s9", display: "Tool calling", pct: 42, base_pct: 7 }] };
const html = (props = {}) => renderToStaticMarkup(
  <RelatedSkills filters={{ skillIds: ["s1"] }} skillNames={["LLMs"]} data={data} onAdd={() => {}} {...props} />);
const text = (h) => h.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

describe("the related panel's explanation", () => {
  it("is one sentence of counts and one of what to do", () => {
    const p = html().match(/<div class="related-head">.*?<p>(.*?)<\/p>/s)[1];
    expect(text(p)).toBe("12 of the 102 jobs the chart counts require LLMs. Click a skill to add it.");
  });

  it("keeps the method behind an info icon a screen reader and a mouse can both reach", () => {
    const h = html();
    expect(h).toContain('class="info-tip"');
    expect(h).toContain(`aria-label="${METHOD}"`);
    expect(h).toContain(`title="${METHOD}"`);
    expect(h).toContain('tabindex="0"');
  });

  it("names both cut-offs the server applies", () => {
    expect(METHOD).toContain("fewer than 5 of these jobs");   // queries.MIN_CO_JOBS
    expect(METHOD).toContain("more than 75% of all jobs");    // queries.BASELINE_CEILING
  });

  it("still shows each row's share against its baseline", () => {
    expect(text(html())).toContain("Tool calling 42% · vs 7% of all jobs");
  });
});

// HIR-882: the line above the chart counts every job in the list (some may have closed);
// this panel counts only the chart's jobs. With no rows to show, the panel's sentence must
// still say which jobs it counts, so "4 jobs" above and "2 do" here read as two counts.
describe("the related panel with no rows", () => {
  const sentence = (props) => text(html({ market: true, ...props }).match(/<div class="related-head">.*?<p>(.*?)<\/p>/s)[1]);
  const rare = { selected_count: 2, total: 102, skills: [] };
  const none = { selected_count: 0, total: 102, skills: [] };

  it("says too few of the chart's jobs require one skill, without 'together'", () => {
    expect(sentence({ data: rare, skillNames: ["Git"] })).toBe(
      "2 of the 102 jobs the chart counts require Git: nothing else they ask for stands out,"
      + " as every other skill is in fewer than 5 of them or in more than 75% of all jobs.");
  });

  it("says too few of the chart's jobs require several skills together", () => {
    expect(sentence({ data: rare, filters: { skillIds: ["s1", "s2"] }, skillNames: ["Git", "PyTorch"] })).toBe(
      "2 of the 102 jobs the chart counts require Git and PyTorch together: nothing else they ask for stands out,"
      + " as every other skill is in fewer than 5 of them or in more than 75% of all jobs.");
  });

  it("says none of the chart's jobs require the skills, naming which jobs", () => {
    expect(sentence({ data: none, filters: { skillIds: ["s1", "s2"] }, skillNames: ["Git", "RAG"] })).toBe(
      "None of the 102 jobs the chart counts require Git and RAG together, so there is nothing to compare.");
    expect(sentence({ data: none, skillNames: ["Git"] })).toBe(
      "None of the 102 jobs the chart counts require Git, so there is nothing to compare.");
  });
});

// HIR-1059: three sentences in this panel could be untrue.
describe("the related panel's sentences stay true", () => {
  const sentence = (props) => text(html({ market: true, ...props }).match(/<div class="related-head">.*?<p>(.*?)<\/p>/s)[1]);
  const heading = (props) => text(html({ market: true, ...props }).match(/<h2[^>]*>(.*?)<\/h2>/s)[1]);

  it("says no job in view, not 'none of the 0 jobs', when the filters leave no jobs", () => {
    const s = sentence({ data: { selected_count: 0, total: 0, skills: [] }, skillNames: ["Docker"] });
    expect(s).toBe("No job in view requires Docker, so there is nothing to compare.");
    expect(s).not.toContain(" 0 ");
  });

  it("does not claim no other skill reaches 5 jobs, since very common skills are set aside", () => {
    // 16 jobs all require Python, 8 also Docker: Python is in all 8 but over the 75% ceiling.
    const s = sentence({ data: { selected_count: 8, total: 16, skills: [] }, skillNames: ["Docker"] });
    expect(s).not.toContain("no other skill appears in at least 5");
    expect(s).toContain("more than 75% of all jobs");
  });

  it("says 'list', not 'require', when 'Required only' is off", () => {
    const all = { skillIds: ["s1"], requirement: "all" };
    expect(heading({ filters: all })).toBe("Jobs listing LLMs also list");
    expect(sentence({ filters: all })).toBe("12 of the 102 jobs the chart counts list LLMs. Click a skill to add it.");
    expect(sentence({ filters: all, data: { selected_count: 9, total: 16, skills: [] } }))
      .toMatch(/^9 of the 16 jobs the chart counts list LLMs:/);
    expect(sentence({ filters: all, data: { selected_count: 0, total: 0, skills: [] } }))
      .toBe("No job in view lists LLMs, so there is nothing to compare.");
    expect(text(html({ market: true, filters: all, data: null }))).toContain("Jobs listing LLMs also list");
  });

  it("titles each row 'Also list' with 'Required only' off, and 'Also require' with it on", () => {
    expect(html({ filters: { skillIds: ["s1"], requirement: "all" } })).toContain('title="Also list Tool calling"');
    expect(html()).toContain('title="Also require Tool calling"');
  });

  it("still says 'require' with 'Required only' on", () => {
    const req = { skillIds: ["s1"], requirement: "required" };
    expect(heading({ filters: req })).toBe("Jobs requiring LLMs also require");
    expect(sentence({ filters: req })).toBe("12 of the 102 jobs the chart counts require LLMs. Click a skill to add it.");
  });
});
