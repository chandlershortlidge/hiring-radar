// @vitest-environment jsdom
// HIR-606 (docs/city-page-ux-spec.md §2, §3, §5): what a visitor with no profile sees.
// Rendered for real, because what matters is what a click does: each invitation opens the
// profile drawer, and the one inside a row does not also open the job.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { Detail, Row } from "./JobList.jsx";
import { EMPTY, fit } from "./profile.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const job = (extra = {}) => ({ id: 1, title: "AI Engineer", company: "Acme", city: "Berlin", status: "open",
  first_seen: "2026-11-20T08:00:00+00:00", sources: [], required_skills: ["python"], nice_skills: [], description_text: "", ...extra });
const skills = [
  { skill_id: "python", requirement: "required", raw_text: "Python", display: "Python" },
  { skill_id: "go", requirement: "nice_to_have", raw_text: "Go", display: "Go" },
];

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });
const draw = (el) => act(() => root.render(el));
const button = (words) => [...box.querySelectorAll("button")].find((b) => b.textContent.includes(words));

describe("a list row without a profile", () => {
  it.each([["a read job", {}], ["a job with no skills", { required_skills: [] }], ["an unread job", { read: false }], ["a US job", { region: "us" }]])(
    "invites on %s", (_, extra) => {
      draw(<Row job={job(extra)} profile={null} taxonomy={{}} />);
      expect(button("Add profile to see match").className).toBe("fit m0 add");
    });

  it("opens the profile, not the job, by click or by key", () => {
    const onOpen = vi.fn(), onOpenProfile = vi.fn();
    draw(<Row job={job()} profile={null} taxonomy={{}} onOpen={onOpen} onOpenProfile={onOpenProfile} />);
    const b = button("Add profile to see match");
    act(() => b.click());
    for (const key of ["Enter", " "]) {
      // Left alone, the browser turns the key into a click on the pill.
      const e = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
      act(() => { b.dispatchEvent(e); });
      expect(e.defaultPrevented).toBe(false);
    }
    expect(onOpenProfile).toHaveBeenCalledTimes(1);
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("shows no invitation once there is a profile", () => {
    draw(<Row job={job()} profile={{ ...EMPTY, skills: ["python"] }} taxonomy={{}} />);
    expect(button("Add profile to see match")).toBeUndefined();
  });
});

describe("an open job without a profile", () => {
  const d = job({ skills });
  const show = (profile, onOpenProfile, detail = d) =>
    draw(<Detail job={detail} d={detail} profile={profile} taxonomy={{}} cov={fit(profile, detail)} onOpenProfile={onOpenProfile} />);

  it.each(["Add profile to see match", "Add your profile"])("opens the profile from '%s'", (words) => {
    const onOpenProfile = vi.fn();
    show(null, onOpenProfile);
    act(() => button(words).click());
    expect(onOpenProfile).toHaveBeenCalledTimes(1);
  });

  it("keeps the match box on a job not read yet", () => {
    show(null, () => {}, job({ read: false, skills: [] }));
    expect(button("Add profile to see match")).toBeTruthy();
  });

  it("draws every chip plain, in both lists", () => {
    show(null, () => {});
    expect([...box.querySelectorAll(".chip")].map((c) => [c.className, c.textContent])).toEqual([["chip", "Python"], ["chip", "Go"]]);
  });
});
