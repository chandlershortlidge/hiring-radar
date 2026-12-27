// HIR-545: the opened job's four fact boxes, and the opened job itself; HIR-604 rebuilt the
// opened job to docs/city-page-ux-spec.md §3–5 (match box and actions in the header, the
// boxes directly under it, then summary, what you'll do, Required / Nice to have, the posting).
//   - The same four boxes on every job in a region: Language in Europe, Salary in the US.
//   - A fact the posting does not state reads "Not specified"; a box is never dropped.
//   - Seniority's second line is the years asked for, and only that.
//   - Nothing on the opened job tells the visitor what they lack.
import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Detail } from "./JobList.jsx";
import { EMPTY, fit, withParents } from "./profile.js";
import {
  NOT_SPECIFIED, educationBox, factBoxes, languageBox, rowSalary, salaryBox, salaryText, seniorityBox, workModeBox, yearsLine,
} from "./jobFacts.js";

const facts = {
  summary: "Build search for lawyers. Ship LLM features.", duties: ["Build retrieval pipelines", "Ship LLM features"],
  work_mode: "hybrid", years_min: 6, years_max: null, salary_min: 250800, salary_max: 286200,
  salary_currency: "USD", salary_period: "year", education_field: "Computer Science or related",
};
const job = (o = {}) => ({
  id: 1, read: true, region: "europe", seniority: "senior", seniority_signal: "Staff AI/ML Engineer",
  degree: "bachelor", degree_requirement: "required", degree_or_equivalent: false, german: null,
  first_seen: "2026-11-30T12:00:00Z", sources: [{ source: "jsearch", url: "https://example.com/1", first_seen: "2026-11-30T12:00:00Z" }],
  skills: [], required_skills: [], nice_skills: [], proposed: [], facts, ...o,
});
const labels = (d) => factBoxes(d).map((b) => b.label);

describe("which boxes", () => {
  it("Europe shows Language, the US shows Salary, always four", () => {
    expect(labels(job())).toEqual(["Seniority", "Education", "On-site · Hybrid · Remote", "Language"]);
    expect(labels(job({ region: "us" }))).toEqual(["Seniority", "Education", "On-site · Hybrid · Remote", "Salary"]);
    expect(labels(job({ facts: null }))).toHaveLength(4);
    // An older response without a region: the city decides.
    expect(labels(job({ region: undefined, city: "Austin" }))[3]).toBe("Salary");
    expect(labels(job({ region: undefined, city: "London" }))[3]).toBe("Language");
  });

  it("a job never read for its facts still shows every box", () => {
    const boxes = factBoxes(job({ region: "us", facts: null, seniority: null }));
    expect(boxes.map((b) => b.value)).toEqual([NOT_SPECIFIED, "Bachelor's", NOT_SPECIFIED, NOT_SPECIFIED]);
  });
});

describe("seniority", () => {
  it("shows the years when the posting gives them", () => {
    expect(seniorityBox(job())).toEqual({ label: "Seniority", value: "Senior", sub: "6+ years" });
  });
  it("shows nothing more when the posting gives no years", () => {
    expect(seniorityBox(job({ facts: { ...facts, years_min: null } })).sub).toBeNull();
    expect(seniorityBox(job({ facts: null })).sub).toBeNull();
  });
  it("is Not specified with nothing to go on", () => {
    expect(seniorityBox(job({ seniority: null })).value).toBe(NOT_SPECIFIED);
  });
  it.each([[{ years_min: 3, years_max: 5 }, "3–5 years"], [{ years_min: 1, years_max: 1 }, "1 year"],
    [{ years_min: 2, years_max: null }, "2+ years"], [{ years_min: null }, null]])("years %j", (f, out) => {
    expect(yearsLine(f)).toBe(out);
  });
});

describe("education", () => {
  it("is the degree, then the field", () => {
    expect(educationBox(job())).toEqual({ label: "Education", value: "Bachelor's", sub: "Computer Science or related" });
  });
  it("says when a degree is only preferred", () => {
    expect(educationBox(job({ degree_requirement: "nice_to_have", facts: null })).sub).toBe("Preferred");
  });
  it("reads No degree asked when the posting asks for none", () => {
    expect(educationBox(job({ degree: null })).value).toBe("No degree asked");
  });
});

// HIR-673, spec §7 "In the job": the Education box shows the visitor's own degree under the
// job's ask, so they judge whether it counts. The four cases on the "Profile sets the
// filters" board, section 5. Never a colour or a warning: the box stays a plain fact.
describe("your degree under the job's ask", () => {
  const me = { ...EMPTY, degree: "bachelor", degree_field: "Journalism" };
  it("degree and field asked: the ask, then You with level and field", () => {
    const b = educationBox(job(), me);
    expect(b).toEqual({ label: "Education", value: "Bachelor's", sub: "Computer Science or related", you: "You: Bachelor's, Journalism" });
    expect(b.warn).toBeUndefined();
  });
  it("or equivalent experience: the ask keeps its words, You under it", () => {
    const b = educationBox(job({ degree: "master", degree_or_equivalent: true }), me);
    expect([b.value, b.sub, b.you]).toEqual(["Master's", "Computer Science or related · or equivalent", "You: Bachelor's, Journalism"]);
  });
  it("no degree asked: no You line", () => {
    expect(educationBox(job({ degree: null }), me)).toEqual({ label: "Education", value: "No degree asked", sub: null });
  });
  it("a higher degree asked than the profile has: You shown plainly, no warning", () => {
    const b = educationBox(job({ degree: "phd" }), me);
    expect([b.value, b.you, b.warn]).toEqual(["PhD", "You: Bachelor's, Journalism", undefined]);
  });
  it("level alone when the profile has no field", () => {
    expect(educationBox(job(), { ...me, degree_field: "  " }).you).toBe("You: Bachelor's");
  });
  it("no You line without a profile, or when the profile has no degree", () => {
    expect(educationBox(job()).you).toBeUndefined();
    expect(educationBox(job(), { ...me, degree: "" }).you).toBeUndefined();
  });
  it("the opened job draws it inside the Education box, after the ask", () => {
    const d = job();
    const html = renderToStaticMarkup(createElement(Detail, { job: d, d, profile: me, taxonomy: {}, cov: fit(me, d) }));
    const box = html.slice(html.indexOf(">Education<"), html.indexOf(">On-site · Hybrid · Remote<"));
    expect(box).toContain('<span class="s">Computer Science or related</span><span class="you">You: Bachelor&#x27;s, Journalism</span>');
    expect(html.match(/class="you"/g)).toHaveLength(1);
  });
});

describe("work mode, language and salary", () => {
  it("names the work mode or says Not specified", () => {
    expect(workModeBox(job()).value).toBe("Hybrid");
    expect(workModeBox(job({ facts: { ...facts, work_mode: null } })).value).toBe(NOT_SPECIFIED);
  });
  it.each([[null, null, "English", null], ["nice_to_have", "stated", "English", "German a plus"],
    ["required", "stated", "German required", null], ["required", "inferred", "German required", null]])(
    "German %s (%s)", (german, basis, value, sub) => {
      expect(languageBox(job({ german, german_basis: basis }))).toMatchObject({ value, sub });
    });
  it("writes yearly salaries in thousands and others in full", () => {
    expect(salaryText(facts)).toBe("$251k–286k");
    expect(salaryText({ salary_min: 65, salary_max: 80, salary_currency: "USD", salary_period: "hour" })).toBe("$65–80");
    expect(salaryText({ salary_min: 90000, salary_max: 90000, salary_currency: "EUR", salary_period: "year" })).toBe("€90k");
    expect(salaryBox(job({ region: "us" }))).toEqual({ label: "Salary", value: "$251k–286k", sub: "per year" });
    expect(salaryBox(job({ region: "us", facts: { ...facts, salary_min: null, salary_max: null } })).value).toBe(NOT_SPECIFIED);
    // HIR-570: a posting that gives only a top figure ("Up to £90,000").
    expect(salaryText({ salary_min: null, salary_max: 90000, salary_currency: "GBP", salary_period: "year" })).toBe("Up to £90k");
    expect(salaryText({ salary_min: null, salary_max: 68, salary_currency: "USD", salary_period: "hour" })).toBe("Up to $68");
  });

  // HIR-695: a list row's pay is the Salary box's value, US jobs only; pay that is not
  // yearly carries its period so an hourly figure never reads as a year's pay.
  it("words a list row's pay as the Salary box does, US jobs only", () => {
    const pay = (salary, city = "San Francisco", extra = {}) => rowSalary({ city, salary, ...extra });
    const yearly = { min: 251000, max: 286000, currency: "USD", period: "year" };
    expect(pay(yearly)).toBe(salaryBox(job({ region: "us" })).value);
    expect(pay({ min: 65, max: 80, currency: "USD", period: "hour" })).toBe("$65–80 per hour");
    expect(pay({ min: null, max: 200000, currency: "USD", period: "year" })).toBe("Up to $200k");
    expect(pay(null)).toBeNull();
    expect(pay(undefined)).toBeNull();
    expect(pay(yearly, "Berlin")).toBeNull();
    expect(pay(yearly, "London")).toBeNull();
    expect(pay(yearly, "Berlin", { region: "us" })).toBe("$251k–286k");
  });
});

describe("the opened job", () => {
  const skills = [
    { skill_id: "python", requirement: "required", raw_text: "Python", display: "Python" },
    { skill_id: "aws", requirement: "required", raw_text: "AWS", display: "AWS" },
    { skill_id: "go", requirement: "nice_to_have", raw_text: "Go", display: "Go" },
  ];
  const d = job({ skills, required_skills: ["python", "aws"], nice_skills: ["go"], german: "required", german_basis: "stated",
    company: "Acme", title: "AI Engineer", city: "Berlin", description_text: "First paragraph.\n\nSecond.\n\nThird." });
  const me = { ...EMPTY, skills: ["python"] };
  const page = (profile, extra = {}) => renderToStaticMarkup(createElement(Detail, {
    job: d, d, profile, taxonomy: {}, cov: profile ? fit(profile, d) : null, onOpenPage: () => {}, onSave: () => {}, ...extra }));

  it("leads with the match box and the actions, then the boxes, the summary, what you'll do, then the skills", () => {
    const html = page(me);
    const at = (s) => html.indexOf(s);
    for (const s of ["match-box", "Apply ↗", ">Save<", facts.summary, "Seniority", "What you&#x27;ll do", ">Required<", ">Nice to have<", "Saved copy"]) {
      expect(at(s), s).toBeGreaterThan(-1);
    }
    expect(at("match-box")).toBeLessThan(at("Apply ↗"));
    expect(at("Apply ↗")).toBeLessThan(at("Seniority"));
    expect(at("Seniority")).toBeLessThan(at(facts.summary));
    expect(at(facts.summary)).toBeLessThan(at("What you&#x27;ll do"));
    expect(at("What you&#x27;ll do")).toBeLessThan(at(">Required<"));
    expect(at(">Required<")).toBeLessThan(at(">Nice to have<"));
    // the match box carries the fraction; the headings carry no counts
    expect(html).toContain("1 of 2 skills");
    expect(html).not.toMatch(/Required[ ·(]+\d|Nice to have[ ·(]+\d/);
  });

  it("never tells the visitor what they lack, and never says must-have", () => {
    for (const html of [page(me), page(null)]) {
      for (const negative of ["Out of reach", "you don", "Missing", "missing,", "not in the taxonomy", "few skills listed", "ust-have", "Also mentioned", "Why "]) {
        expect(html).not.toContain(negative);
      }
    }
  });

  it("without a profile, the must-haves lead", () => {
    const html = page(null);
    expect(html).toContain(">Required<");
    expect(html).not.toContain("Your skills");
    // HIR-606: the match box is the invitation to add a profile, never a score
    // HIR-737: the ring greyed out, the job's real count, and "See how you match"
    expect(html).toContain('<div class="match-box add">');
    expect(html).toContain('<span class="b">This job asks for 2 skills</span>');
    expect(html).toContain('<button type="button" class="btn primary match-go">See how you match</button>');
    expect(html).not.toContain("2 required");
    expect(html).toContain("Have these skills? Add your profile and every job gets a match score.");
    expect(html).toMatch(/Nice to have.*<button[^>]*>Add your profile<\/button>/s);
    expect(page(me)).not.toContain("Have these skills?");
    expect(page(me)).not.toContain("Upload your CV");
    // every chip plain: no tick, no "+"
    expect(html).not.toContain('class="chip have"');
    expect(html).not.toContain('class="plus"');
  });

  it("marks the German-required box with its edge, and puts German a plus under Nice to have", () => {
    expect(page(me)).toContain('class="fact warn"');
    // the coloured box says what it means (spec §4, HIR-698), never "German" alone
    expect(page(me)).toMatch(/class="fact warn".*German required/s);
    const plus = job({ skills, german: "nice_to_have", german_basis: "stated" });
    const html = renderToStaticMarkup(createElement(Detail, { job: plus, d: plus, profile: { ...me, languages: ["English", "German"] }, taxonomy: {}, cov: fit(me, plus) }));
    expect(html).not.toContain('class="fact warn"');
    expect(html).toMatch(/Nice to have.*✓<\/span>German/s);
    // not a taxonomy skill, so a US job never gets the chip
    const us = job({ skills, region: "us", german: "nice_to_have" });
    expect(renderToStaticMarkup(createElement(Detail, { job: us, d: us, profile: me, taxonomy: {}, cov: fit(me, us) }))).not.toContain(">German<");
  });

  it("shows two paragraphs of the posting, then Read more", () => {
    const html = page(null);
    expect(html).toContain('<pre class="posting">First paragraph.\n\nSecond.</pre>');
    expect(html).toMatch(/<button type="button" class="btn read-more" aria-expanded="false">Read more<svg/);
    expect(html).toContain("Saved 30 Nov 2026 · via JSearch (Google for Jobs)");
  });

  // HIR-603 (Knowunity, job 3098): the must-have block showed the visitor's nice-to-haves and
  // hid a required skill they lacked, under "2 of 3 must-haves" with seven chips.
  describe("with a profile, the must-have block is exactly what the posting requires", () => {
    const sk = [
      { skill_id: "llms", requirement: "required", raw_text: "LLMs", display: "LLMs" },
      { skill_id: "prompt-engineering", requirement: "required", raw_text: "prompting", display: "Prompt engineering" },
      { skill_id: "go", requirement: "required", alternative_group: 1, raw_text: "Go", display: "Go" },
      { skill_id: "python", requirement: "required", alternative_group: 1, raw_text: "Python", display: "Python" },
      { skill_id: "typescript", requirement: "required", alternative_group: 1, raw_text: "TS", display: "TypeScript" },
      { skill_id: "openai-api", requirement: "nice_to_have", raw_text: "OpenAI", display: "OpenAI API" },
      { skill_id: "postgresql", requirement: "nice_to_have", raw_text: "Postgres", display: "PostgreSQL" },
    ];
    const kd = job({ skills: sk });
    const you = { ...EMPTY, skills: ["llms", "python", "openai-api", "postgresql"] };
    const html = renderToStaticMarkup(createElement(Detail, {
      job: kd, d: kd, profile: you, taxonomy: {}, cov: fit(you, kd), onOpenPage: () => {}, onAddToProfile: () => {} }));
    const split = html.indexOf(">Nice to have<");
    const must = html.slice(html.indexOf(">Required<"), split);
    const also = html.slice(split);

    it("counts three must-haves and shows three items: two skills and one group", () => {
      expect(html).toContain("2 of 3 required");
      expect((must.match(/class="chip-group(?: met)?"/g) || []).length).toBe(1);
      // Two single skills plus the group's three members, each its own chip.
      expect((must.match(/class="chip(?: have)?(?: on)?"/g) || []).length).toBe(5);
    });
    it("shows a group as one labelled box with each member as its own chip, met when any is had", () => {
      expect(must).toContain("Any one of");
      expect(must).toContain('class="chip-group met"');
      for (const name of ["Go", "Python", "TypeScript"]) expect(must).toMatch(new RegExp(`>${name}(<span class="plus">|</button>)`));
      expect(must).not.toContain("Go, Python or TypeScript");
    });
    it("keeps a required skill the visitor lacks in the must-have block, with a + to add it", () => {
      expect(must).toContain("Prompt engineering");
      expect(must).toMatch(/Prompt engineering<span class="plus">\+<\/span>/);
      expect(also).not.toContain("Prompt engineering");
    });
    it("keeps nice-to-haves the visitor has under Nice to have, ticked", () => {
      expect(must).not.toContain("OpenAI API");
      expect(must).not.toContain("PostgreSQL");
      expect(also).toContain("OpenAI API");
      expect(also).toMatch(/✓<\/span>OpenAI API/);
    });
  });

  // HIR-660 (Simon-Kucher, "AI Engineer - AI Lab"): Daniel has AWS, and the posting's one line
  // "cloud platforms, e.g. Azure and AWS" showed the group ticked and "Cloud +" as missing.
  it("Simon-Kucher: ticks Cloud for a profile with AWS and counts it once", () => {
    const sk = [
      { skill_id: "python", requirement: "required", raw_text: "Python", display: "Python" },
      { skill_id: "cloud", requirement: "required", raw_text: "cloud platforms", display: "Cloud" },
      { skill_id: "aws", requirement: "required", alternative_group: 1, raw_text: "AWS", display: "AWS" },
      { skill_id: "azure", requirement: "required", alternative_group: 1, raw_text: "Azure", display: "Azure" },
    ];
    const kd = job({ skills: sk });
    const daniel = withParents({ ...EMPTY, skills: ["python", "aws"] }, [{ id: "aws", parents: ["cloud"] }, { id: "azure", parents: ["cloud"] }]);
    const html = renderToStaticMarkup(createElement(Detail, {
      job: kd, d: kd, profile: daniel, taxonomy: {}, cov: fit(daniel, kd), onOpenPage: () => {}, onAddToProfile: () => {} }));
    expect(html).toMatch(/✓<\/span>Cloud/);
    expect(html).not.toMatch(/Cloud<span class="plus">/);
    expect(html).toContain("2 of 2 required");
  });

  // Spec §5: six nice-to-haves show; the rest sit behind an underlined "+N more" text link,
  // not a chip, which expands in place and becomes "Show less".
  it("caps the nice-to-haves at six behind a +N more text link", () => {
    const many = Array.from({ length: 9 }, (_, i) => ({ skill_id: `n${i}`, requirement: "nice_to_have", raw_text: `n${i}`, display: `Nice ${i}` }));
    const md = job({ skills: many });
    const html = renderToStaticMarkup(createElement(Detail, { job: md, d: md, profile: null, taxonomy: {}, cov: null }));
    expect(html).toContain("Nice 5");
    expect(html).not.toContain("Nice 6");
    expect(html).toContain('<button type="button" class="link more">+3 more</button>');
    expect(html).not.toContain('class="chip more"');
    const few = job({ skills: many.slice(0, 6) });
    expect(renderToStaticMarkup(createElement(Detail, { job: few, d: few, profile: null, taxonomy: {}, cov: null }))).not.toContain("more</button>");
  });

  it("shows the destination host under Apply and on its title/aria-label, with safe fallback (HIR-1314)", () => {
    const direct = job({ apply_url: "https://boards.greenhouse.io/acme/jobs/123" });
    const directHtml = renderToStaticMarkup(createElement(Detail, { job: direct, d: direct, profile: null, taxonomy: {}, cov: null }));
    expect(directHtml).toContain('title="Apply on boards.greenhouse.io"');
    expect(directHtml).toContain('aria-label="Apply on boards.greenhouse.io"');
    expect(directHtml).toContain('<span class="apply-host">Opens on boards.greenhouse.io</span>');

    const withWww = job({ apply_url: "https://www.arbeitnow.com/view/ai-engineer-1" });
    const wwwHtml = renderToStaticMarkup(createElement(Detail, { job: withWww, d: withWww, profile: null, taxonomy: {}, cov: null }));
    expect(wwwHtml).toContain('<span class="apply-host">Opens on arbeitnow.com</span>');

    const unparseable = job({ apply_url: "not-a-valid-url", sources: [] });
    const fallbackHtml = renderToStaticMarkup(createElement(Detail, { job: unparseable, d: unparseable, profile: null, taxonomy: {}, cov: null }));
    expect(fallbackHtml).toContain("Apply ↗</a>");
    expect(fallbackHtml).not.toContain("apply-host");
    expect(fallbackHtml).not.toContain("Opens on");

    const noUrl = job({ apply_url: "", sources: [] });
    const noUrlHtml = renderToStaticMarkup(createElement(Detail, { job: noUrl, d: noUrl, profile: null, taxonomy: {}, cov: null }));
    expect(noUrlHtml).not.toContain("btn apply");
    expect(noUrlHtml).not.toContain("apply-host");
  });
});
