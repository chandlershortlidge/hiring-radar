// @vitest-environment jsdom
// HIR-606 (docs/city-page-ux-spec.md §2, §3, §5): what a visitor with no profile sees.
// Rendered for real, because what matters is what a click does: each invitation opens the
// profile drawer. Since HIR-694 the rows carry none; since HIR-698 the opened job's match
// box is the one invitation, and the card that sat above the list is gone; since HIR-710
// it is the scored box with a link to the profile in place of the percentage.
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

// HIR-694: the "Add profile to see match" pill left the rows.
describe("a list row without a profile", () => {
  it.each([["a read job", {}], ["a job with no skills", { required_skills: [] }], ["an unread job", { read: false }], ["a US job", { region: "us" }]])(
    "carries no invitation on %s", (_, extra) => {
      draw(<Row job={job(extra)} profile={null} taxonomy={{}} />);
      expect(box.querySelector("button")).toBeNull();
      expect(box.textContent).not.toContain("Add profile to see match");
    });
});

describe("an open job without a profile", () => {
  const d = job({ skills });
  const show = (profile, onOpenProfile, detail = d) =>
    draw(<Detail job={detail} d={detail} profile={profile} taxonomy={{}} cov={fit(profile, detail)} onOpenProfile={onOpenProfile} />);

  // HIR-710: the match box is the scored box exactly — solid plum, "Match", the hairline —
  // with a white link where the percentage would be, in Chandler's words. No pale box, no
  // "Upload your CV" button.
  it("reads 'Create a profile to see your match' in the scored box's place, over 'Match'", () => {
    show(null, () => {});
    const m = box.querySelector(".match-box");
    expect(m.className).toBe("match-box add");
    expect(m.tagName).toBe("DIV");
    expect([...m.children].map((c) => [c.tagName, c.className, c.textContent])).toEqual([
      ["BUTTON", "match-link", "Create a profile to see your match"], ["SPAN", "l", "Match"], ["SPAN", "b", "\u00a0"]]);
    expect(m.className).not.toContain("none");
    expect(box.textContent).not.toContain("Upload your CV");
    expect(box.textContent).not.toContain("Your match");
  });

  it("opens the profile drawer at its top, not at the CV upload, from the match box", () => {
    const onOpenProfile = vi.fn();
    show(null, onOpenProfile);
    act(() => box.querySelector(".match-box button").click());
    expect(onOpenProfile).toHaveBeenCalledTimes(1);
    expect(onOpenProfile).toHaveBeenCalledWith();
  });

  it("opens the profile from 'Add your profile'", () => {
    const onOpenProfile = vi.fn();
    show(null, onOpenProfile);
    act(() => button("Add your profile").click());
    expect(onOpenProfile).toHaveBeenCalledTimes(1);
  });

  it("keeps the match box on a job not read yet", () => {
    show(null, () => {}, job({ read: false, skills: [] }));
    expect(box.querySelector(".match-box button").textContent).toBe("Create a profile to see your match");
  });

  it("shows the scored box, not the link, with a profile", () => {
    show({ ...EMPTY, skills: ["python"] }, () => {});
    expect(box.querySelector(".match-box").className).not.toContain("add");
    expect(box.querySelector(".match-box button")).toBeNull();
  });

  it("draws every chip plain, in both lists", () => {
    show(null, () => {});
    expect([...box.querySelectorAll(".chip")].map((c) => [c.className, c.textContent])).toEqual([["chip", "Python"], ["chip", "Go"]]);
  });
});
