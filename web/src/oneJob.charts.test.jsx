// @vitest-environment jsdom
// HIR-887: "1 jobs" was fixed in the job list (HIR-791) but the skill chart's hover box and
// screen-reader label, and the city comparison's column heads, still said "1 jobs". They
// now use the job list's own wording helper (jobCount), so one job reads "1 job".
import { afterEach, describe, expect, it } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import SkillChart from "./SkillChart.jsx";
import CompareChart from "./CompareChart.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let host, root;
function mount(el) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root.render(el));
}
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("the skill chart with a skill in one job", () => {
  const data = {
    total: 9,
    skills: [
      { skill_id: "rag", display: "RAG", count: 3, by_city: {} },
      { skill_id: "dspy", display: "DSPy", count: 1, by_city: {} },
    ],
  };
  const row = (name) => [...host.querySelectorAll(".bar-row")].find((r) => r.textContent.includes(name));

  it("says 1 job in the hover box", () => {
    mount(<SkillChart data={data} selected={[]} onSelect={() => {}} jobsLabel="open jobs" />);
    act(() => row("DSPy").dispatchEvent(new MouseEvent("mouseover", { bubbles: true, clientX: 400, clientY: 120 })));
    const text = document.querySelector(".tip").textContent;
    expect(text).toContain("1 job · 11% of 9 open jobs");
    expect(text).not.toContain("1 jobs");
  });

  // HIR-1059: with one job in the whole chart, its label is singular too.
  it("says 'of 1 open AI Engineer job' when the chart holds one job, and still 'jobs' for nine", () => {
    const one = { total: 1, skills: [{ skill_id: "rag", display: "RAG", count: 1, by_city: {} }] };
    mount(<SkillChart data={one} selected={[]} onSelect={() => {}} jobsLabel="open AI Engineer jobs" />);
    act(() => row("RAG").dispatchEvent(new MouseEvent("mouseover", { bubbles: true, clientX: 400, clientY: 120 })));
    expect(document.querySelector(".tip").textContent).toContain("1 job · 100% of 1 open AI Engineer job");
    expect(document.querySelector(".tip").textContent).not.toContain("1 open AI Engineer jobs");
    act(() => root.unmount()); host.remove();
    mount(<SkillChart data={data} selected={[]} onSelect={() => {}} jobsLabel="open AI Engineer jobs" />);
    act(() => row("DSPy").dispatchEvent(new MouseEvent("mouseover", { bubbles: true, clientX: 400, clientY: 120 })));
    expect(document.querySelector(".tip").textContent).toContain("of 9 open AI Engineer jobs");
  });

  it("says 1 job to a screen reader, and still 3 jobs for three", () => {
    mount(<SkillChart data={data} selected={[]} onSelect={() => {}} />);
    const labels = [...host.querySelectorAll("[aria-label]")].map((e) => e.getAttribute("aria-label"));
    expect(labels).toContain("DSPy, 1 job, 11%. Filter job list");
    expect(labels).toContain("RAG, 3 jobs, 33%. Filter job list");
  });
});

describe("the city comparison with a city of one job", () => {
  it("heads the column Munich · 1 job", () => {
    const data = {
      city_totals: { Berlin: 4, Munich: 1 },
      skills: [{ skill_id: "rag", display: "RAG", count: 3, by_city: { Berlin: 2, Munich: 1 } }],
    };
    mount(<CompareChart data={data} selected={[]} onSelect={() => {}} onSelectCity={() => {}} cities={["Berlin", "Munich"]} />);
    const heads = [...host.querySelectorAll(".cty-h")].map((b) => b.textContent);
    expect(heads).toEqual(["Berlin · 4 jobs", "Munich · 1 job"]);
  });
});
