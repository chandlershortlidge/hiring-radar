// @vitest-environment jsdom
// HIR-606 (docs/city-page-ux-spec.md §2, §3, §5): what a visitor with no profile sees.
// Rendered for real, because what matters is what a click does: each invitation opens the
// profile drawer. Since HIR-694 the rows carry none; since HIR-698 the opened job's match
// box is the one invitation, and the card that sat above the list is gone; since HIR-737
// it is the match ring greyed out, with a "See how you match" button under it.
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

  // HIR-737: the ring greyed out — "?" over "MATCH", the job's real count of required
  // skills under it, then "See how you match" in Chandler's words. No percentage, no
  // "Upload your CV" button.
  it("shows the greyed ring, '?', the job's skill count and 'See how you match'", () => {
    show(null, () => {});
    const m = box.querySelector(".match-box");
    expect(m.className).toBe("match-box add");
    expect(m.querySelector(".ring .n").textContent).toBe("?");
    expect(m.querySelector(".ring .l").textContent).toBe("Match");
    expect(m.querySelector(".match-side .b").textContent).toBe("This job asks for 1 skill");
    expect(m.querySelector("button.match-go").textContent).toBe("See how you match");
    expect(m.textContent).not.toMatch(/\d+%/);
    expect(box.textContent).not.toContain("Upload your CV");
    expect(box.textContent).not.toContain("Create a profile to see your match");
  });

  it("counts every required skill the job asks for", () => {
    const req = (id) => ({ skill_id: id, requirement: "required", raw_text: id, display: id });
    const many = job({ skills: [...skills, req("aws"), req("sql")], required_skills: ["python", "aws", "sql"] });
    show(null, () => {}, many);
    expect(box.querySelector(".match-side .b").textContent).toBe("This job asks for 3 skills");
  });

  it("draws the same fixed grey arc on every job: decoration, not a score", () => {
    const arc = () => box.querySelector(".ring .arc").getAttribute("stroke-dasharray");
    show(null, () => {});
    const one = arc();
    show(null, () => {}, job({ id: 2, skills, required_skills: ["python", "aws", "sql", "go"] }));
    expect(arc()).toBe(one);
  });

  it.each([["the button", "button.match-go"], ["the ring", "button.ring"]])(
    "opens the profile drawer at its top, not at the CV upload, from %s", (_, sel) => {
      const onOpenProfile = vi.fn();
      show(null, onOpenProfile);
      act(() => box.querySelector(`.match-box ${sel}`).click());
      expect(onOpenProfile).toHaveBeenCalledTimes(1);
      expect(onOpenProfile).toHaveBeenCalledWith();
    });

  it("leaves the button as the only keyboard stop: the ring is mouse-only", () => {
    show(null, () => {});
    expect(box.querySelector("button.ring").getAttribute("tabindex")).toBe("-1");
  });

  it("opens the profile from 'Add your profile'", () => {
    const onOpenProfile = vi.fn();
    show(null, onOpenProfile);
    act(() => button("Add your profile").click());
    expect(onOpenProfile).toHaveBeenCalledTimes(1);
  });

  it("keeps the button on a job not read yet, and invents no count", () => {
    show(null, () => {}, job({ read: false, skills: [] }));
    expect(box.querySelector(".match-box button.match-go").textContent).toBe("See how you match");
    expect(box.querySelector(".match-side .b").textContent).toBe("Not read yet");
  });

  it("shows the scored ring, not the button, with a profile", () => {
    show({ ...EMPTY, skills: ["python"] }, () => {});
    expect(box.querySelector(".match-box").className).toBe("match-box scored");
    expect(box.querySelector(".match-box button")).toBeNull();
    expect(box.querySelector(".match-side .b").textContent).toBe("1 of 1 skill");
  });

  it("draws every chip plain, in both lists", () => {
    show(null, () => {});
    expect([...box.querySelectorAll(".chip")].map((c) => [c.className, c.textContent])).toEqual([["chip", "Python"], ["chip", "Go"]]);
  });
});
