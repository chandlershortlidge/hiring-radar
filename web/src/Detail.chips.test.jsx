// @vitest-environment jsdom
// HIR-784: with a profile, a skill chip in the opened job only adds or removes the skill.
// Once a chip was ticked, a tap only showed the posting's quote, so a skill added by
// mistake could only come off in the profile drawer. Rendered for real, with the same add
// and remove the app uses, because what matters is what each tap leaves on screen.
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { Detail } from "./JobList.jsx";
import { dropSkill, fit, skillsGiving, withParents } from "./profile.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const TAX = [{ id: "cloud" }, { id: "aws", parents: ["cloud"] }, { id: "python" }, { id: "serving" }];
const NAMES = { cloud: "Cloud", aws: "AWS", python: "Python", serving: "Model serving" };
const skill = (skill_id, requirement = "required") =>
  ({ skill_id, requirement, raw_text: `${NAMES[skill_id]} wanted`, display: NAMES[skill_id] });
const d = { id: 7, title: "ML engineer", company: "Acme", city: "Berlin", status: "open",
  first_seen: "2026-12-01T08:00:00+00:00", sources: [], description_text: "Build things.",
  skills: [skill("python"), skill("serving"), skill("cloud", "nice_to_have")] };

let box, root, saved;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

// What App does: the saved profile, the match's copy with parents, add and remove.
function Harness({ start }) {
  const [s, setS] = useState(start);
  saved = s;
  const profile = withParents(s, TAX);
  return <Detail job={d} d={d} profile={profile} taxonomy={NAMES} cov={fit(profile, d)}
    onAddToProfile={(id) => setS({ ...s, skills: [...s.skills, id] })}
    onRemoveFromProfile={(id) => setS(dropSkill(s, profile, id))} />;
}
const chip = (name) => [...box.querySelectorAll("button.chip")].find((b) => b.textContent.replace(/[✓+]/g, "") === name);
const tap = (name) => act(() => chip(name).click());
const line = () => box.querySelector(".match-box").getAttribute("aria-label");

describe("with a profile", () => {
  const show = (skills) => act(() => root.render(<Harness start={{ skills }} />));

  it("adds, removes and adds again on the same chip, and the match follows", () => {
    show(["python"]);
    expect(line()).toBe("Match: 1 of 2 required skills");
    expect(chip("Model serving").title).toBe("Add Model serving to your profile");

    tap("Model serving");
    expect(saved.skills).toEqual(["python", "serving"]);
    expect(chip("Model serving").className).toContain("have");
    expect(chip("Model serving").title).toBe("Remove Model serving from your profile");
    expect(line()).toBe("Match: 2 of 2 required skills");

    tap("Model serving");
    expect(saved.skills).toEqual(["python"]);
    expect(chip("Model serving").className).not.toContain("have");
    expect(chip("Model serving").textContent).toContain("+");
    expect(line()).toBe("Match: 1 of 2 required skills");

    tap("Model serving");
    expect(saved.skills).toEqual(["python", "serving"]);
    expect(line()).toBe("Match: 2 of 2 required skills");
    expect(box.querySelector(".quote")).toBeNull();
  });

  it("removes a skill that was in the profile before this page", () => {
    show(["python", "aws"]);
    tap("Python");
    expect(saved.skills).toEqual(["aws"]);
    expect(chip("Python").className).not.toContain("have");
    expect(box.querySelector(".quote")).toBeNull();
  });

  it("un-ticks a chip ticked through a skill under it, by removing that skill", () => {
    show(["python", "aws"]);
    expect(chip("Cloud").className).toContain("have");
    expect(chip("Cloud").title).toBe("Remove Cloud, AWS from your profile");
    tap("Cloud");
    expect(saved.skills).toEqual(["python"]);
    expect(chip("Cloud").className).not.toContain("have");
  });
});

describe("without a profile", () => {
  it("a tap still shows the posting's quote", () => {
    act(() => root.render(<Detail job={d} d={d} profile={null} taxonomy={NAMES} cov={null} />));
    expect(chip("Python").title).toBe("Show the quote");
    tap("Python");
    expect(box.querySelector(".quote").textContent).toContain("Python wanted");
  });
});

describe("skillsGiving", () => {
  it("is the skill itself and the profile's skills under it", () => {
    const p = withParents({ skills: ["aws", "cloud", "python"] }, TAX);
    expect(skillsGiving(p, "cloud")).toEqual(["aws", "cloud"]);
    expect(skillsGiving(p, "python")).toEqual(["python"]);
    expect(skillsGiving(p, "serving")).toEqual([]);
  });
});
