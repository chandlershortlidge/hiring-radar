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
