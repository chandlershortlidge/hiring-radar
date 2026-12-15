// @vitest-environment jsdom
// HIR-628: "Read more" (now "Read more", HIR-785) stayed open on every job after one click, and could not be
// closed. The pane kept one opened-job view and handed it each new job, so what the
// visitor had expanded on one job carried over to the next. Rendered for real, because
// what matters is what a click, then opening another job, leaves on screen.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { Detail, JobPane } from "./JobList.jsx";
import { api } from "./api.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const paras = (n, tag) => Array.from({ length: n }, (_, i) => `${tag} paragraph ${i + 1}.`).join("\n\n");
const nice = (n) => Array.from({ length: n }, (_, i) =>
  ({ skill_id: `s${i}`, requirement: "nice_to_have", raw_text: `Skill ${i} wanted`, display: `Skill ${i}` }));
const job = (id, extra = {}) => ({ id, title: `Job ${id}`, company: "Acme", city: "Berlin", status: "open",
  first_seen: "2026-11-20T08:00:00+00:00", sources: [], required_skills: [], nice_skills: [],
  skills: nice(9), description_text: paras(5, `Job ${id}`), ...extra });
const jobs = { 1: job(1), 2: job(2) };

let box, root;
beforeEach(() => {
  box = document.createElement("div"); document.body.append(box); root = createRoot(box);
  vi.spyOn(api, "job").mockImplementation((id) => Promise.resolve(jobs[id]));
});
afterEach(() => { act(() => root.unmount()); box.remove(); vi.restoreAllMocks(); });
const button = (words) => [...box.querySelectorAll("button")].find((b) => b.textContent.includes(words));
const posting = () => [...box.querySelectorAll("pre.posting")].map((p) => p.textContent).join("\n\n");
const buttons = (words) => [...box.querySelectorAll("button")].filter((b) => b.textContent === words);
// Opens a job in the pane and waits for its detail to arrive, as the list does on a click or j / k.
const open = async (id) => { await act(async () => root.render(<JobPane job={jobs[id]} profile={null} taxonomy={{}} />)); };

describe("opening another job in the pane", () => {
  it("shows it collapsed, and the first job is collapsed again on the way back", async () => {
    await open(1);
    act(() => button("Read more").click());
    expect(posting()).toContain("Job 1 paragraph 5.");

    await open(2);
    expect(posting()).not.toContain("Job 2 paragraph 3.");
    expect(button("Read more")).toBeDefined();

    await open(1);
    expect(posting()).not.toContain("Job 1 paragraph 3.");
    expect(button("Read more")).toBeDefined();
  });

  it("closes the extra nice-to-haves and an opened skill quote", async () => {
    await open(1);
    act(() => button("+3 more").click());
    act(() => button("Skill 0").click());
    expect(button("Skill 8")).toBeDefined();
    expect(box.querySelector(".quote")).not.toBeNull();

    await open(2);
    expect(button("Skill 8")).toBeUndefined();
    expect(button("+3 more")).toBeDefined();
    expect(box.querySelector(".quote")).toBeNull();
  });
});

describe("Read more and Read less (HIR-785)", () => {
  const show = (d) => act(() => root.render(<Detail job={d} d={d} profile={null} taxonomy={{}} />));
  let scrolled;
  beforeEach(() => { scrolled = vi.fn(); Element.prototype.scrollIntoView = scrolled; });
  afterEach(() => { delete Element.prototype.scrollIntoView; });

  it("opens to Read less in the same place, with the rest below it and a second Read less at the end", () => {
    show(jobs[1]);
    expect(buttons("Read more")).toHaveLength(1);
    expect(buttons("Read less")).toHaveLength(0);
    const first = buttons("Read more")[0];
    expect(first.getAttribute("aria-expanded")).toBe("false");
    expect(first.className).toBe("btn read-more");

    act(() => first.click());
    expect(buttons("Read more")).toHaveLength(0);
    const less = buttons("Read less");
    expect(less).toHaveLength(2);
    // the tapped button is the same element, still right after the first two paragraphs
    expect(less[0]).toBe(first);
    expect(first.getAttribute("aria-expanded")).toBe("true");
    expect(first.previousElementSibling.textContent).toBe("Job 1 paragraph 1.\n\nJob 1 paragraph 2.");
    expect(first.nextElementSibling.textContent).toBe("Job 1 paragraph 3.\n\nJob 1 paragraph 4.\n\nJob 1 paragraph 5.");
    expect(less[1].previousElementSibling).toBe(first.nextElementSibling);
    expect(posting()).toContain("Job 1 paragraph 5.");
  });

  for (const which of [0, 1]) {
    it(`folds from the ${which ? "bottom" : "top"} Read less and brings the button back into view`, () => {
      show(jobs[1]);
      act(() => buttons("Read more")[0].click());
      act(() => buttons("Read less")[which].click());
      expect(posting()).toBe("Job 1 paragraph 1.\n\nJob 1 paragraph 2.");
      expect(buttons("Read less")).toHaveLength(0);
      expect(buttons("Read more")).toHaveLength(1);
      expect(scrolled).toHaveBeenCalledTimes(1);
      expect(scrolled.mock.contexts[0].textContent).toBe("Read more");
    });
  }

  it("is not offered when the whole description already shows", () => {
    show(job(3, { description_text: paras(2, "Short") }));
    expect(buttons("Read more")).toHaveLength(0);
    expect(buttons("Read less")).toHaveLength(0);
  });
});
