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
      "2 of the 102 jobs the chart counts require Git: too few to say what else they ask for,"
      + " as no other skill appears in at least 5 of them.");
  });

  it("says too few of the chart's jobs require several skills together", () => {
    expect(sentence({ data: rare, filters: { skillIds: ["s1", "s2"] }, skillNames: ["Git", "PyTorch"] })).toBe(
      "2 of the 102 jobs the chart counts require Git and PyTorch together: too few to say what else they ask for,"
      + " as no other skill appears in at least 5 of them.");
  });

  it("says none of the chart's jobs require the skills, naming which jobs", () => {
    expect(sentence({ data: none, filters: { skillIds: ["s1", "s2"] }, skillNames: ["Git", "RAG"] })).toBe(
      "None of the 102 jobs the chart counts require Git and RAG together, so there is nothing to compare.");
    expect(sentence({ data: none, skillNames: ["Git"] })).toBe(
      "None of the 102 jobs the chart counts require Git, so there is nothing to compare.");
  });
});
