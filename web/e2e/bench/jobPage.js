// What a visitor reads on one job's own page (HIR-1007), shared by the suites that hold a
// job to its written-down answer (known-jobs.spec.js) and that compare the AI assistant
// connection's answer with the page (assistant.spec.js, HIR-1009).
//
// Does: open /jobs/<id> and return what a visitor reads there, in the `seen` shape of
// compare.js. Does NOT: decide what is right (compare.js does).
import { expect } from "@playwright/test";
import { PLACES } from "../../src/format.js";
import { salaryBox } from "../../src/jobFacts.js";

export const slugOf = (city) => PLACES.find((p) => p.name === city)?.slug;
export const isUS = (city) => PLACES.find((p) => p.name === city)?.group === "United States";
const boxWords = (box) => (box.value === "Not specified" ? null : [box.value, box.sub].filter(Boolean).join(" "));

// What the job's own page shows.
export async function readJobPage(page, id) {
  const answer = page.waitForResponse((r) => new URL(r.url()).pathname === `/api/jobs/${id}`);
  await page.goto(`/jobs/${id}`);
  const sent = await answer;
  if (sent.status() === 404) {
    await expect(page.locator(".empty")).toContainText(`There is no job #${id}`);
    return { state: "gone" };
  }
  const data = await sent.json();
  await expect(page.locator("#job-title")).toBeVisible();
  const seen = await page.evaluate(() => {
    const text = (el) => (el ? el.textContent.trim() : null);
    const lede = document.querySelector(".pane-lede");
    // The employer is the lede's first text, after the "New" tag when there is one.
    const company = [...lede.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.textContent).join("").split(" · ")[0].trim();
    const facts = {};
    for (const f of document.querySelectorAll(".facts .fact")) {
      facts[text(f.querySelector(".k"))] = { value: text(f.querySelector(".v")), sub: text(f.querySelector(".s")) };
    }
    const chips = {};
    for (const h of document.querySelectorAll(".sec.skills h4")) {
      const next = h.nextElementSibling;
      chips[text(h)] = next ? [...next.querySelectorAll(".chip")].map((c) => text(c)) : [];
    }
    return {
      title: text(document.querySelector("#job-title")),
      company,
      cities: (lede.querySelector("span[title]:not(.new-tag)")?.getAttribute("title") || "").split(", ").filter(Boolean),
      facts,
      chips,
      unread: Boolean(document.querySelector(".cover.unread")),
    };
  });
  const box = seen.facts.Salary || salaryBox(data);
  return {
    state: seen.unread ? "unread" : "shown",
    title: seen.title,
    company: seen.company,
    cities: seen.cities,
    salary: boxWords(box),
    seniority: seen.facts.Seniority?.value ?? null,
    language: seen.facts.Language?.value ?? null,
    required: seen.chips.Required || [],
    nice_to_have: (seen.chips["Nice to have"] || []).filter((c) => c !== "German a plus"),
  };
}
