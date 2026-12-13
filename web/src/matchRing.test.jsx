// HIR-783: two things in the opened job's header that moved or spilled on a phone.
//
// 1. The number in the match ring was in the typewriter font and carried the 8 px left
//    margin of the site's other counts, so "100%" ran over the ring's edge on a phone.
// 2. Tapping Save turned it into "Saved", a wider word, so the button grew and squeezed
//    Apply beside it.
//
// vitest has no layout engine, so the fit is worked out from the stylesheet's sizes and
// the widths of the characters in the font the page ships (IBM Plex Sans Bold: every digit
// 0.6 of the font size, "%" 0.974, and so on, read from the @fontsource file). The PR's screenshots,
// measured in a real browser, are the evidence that it looks right.
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { Detail, MatchBox } from "./JobList.jsx";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const at = css.indexOf("@media (max-width: 720px)");
const desktop = css.slice(0, at);
const phone = css.slice(at);
const rule = (sheet, selector) => {
  const i = sheet.indexOf(`${selector} {`);
  expect(i, `no rule for ${selector}`).toBeGreaterThanOrEqual(0);
  return sheet.slice(i, sheet.indexOf("}", i));
};
const px = (body, prop) => Number(body.match(new RegExp(`(?:^|[;{ ])${prop}:\\s*([\\d.]+)px`))[1]);

// IBM Plex Sans Bold advance widths, as a share of the font size: the characters the ring
// can show ("100%", "Low" under the low-match line, "…" while unread, "?" with no profile).
const ADVANCE = { digit: 0.6, "%": 0.974, L: 0.53, o: 0.564, w: 0.841, "…": 0.897, "?": 0.5 };
const textWidth = (text, size, tracking = -0.02) =>
  [...text].reduce((w, c) => w + (/\d/.test(c) ? ADVANCE.digit : ADVANCE[c]) + tracking, 0) * size;
// The ring is drawn in a 96-unit square: track radius 42, stroke 8, so 38 units of clear
// radius inside it, scaled to the ring's size on screen.
const insideWidth = (ringPx) => 2 * 38 * (ringPx / 96);

describe("the number in the match ring", () => {
  const n = rule(desktop, ".match-box .n");

  it("is in the page's own font, not the typewriter font", () => {
    expect(n).toMatch(/font-family:\s*var\(--sans\)/);
    expect(n).not.toContain("--mono");
    expect(rule(phone, ".match-box .n")).not.toContain("--mono");
  });

  it("drops the left margin the site's other counts carry", () => {
    expect(n).toMatch(/margin:\s*0;/);
  });

  it.each([
    ["desktop", desktop, 96],
    ["phone", phone, 56],
  ])("fits \"100%%\", \"Low\", \"…\" and \"?\" inside the ring on %s, with room to spare", (_, sheet, ring) => {
    expect(px(rule(sheet, ".match-box .ring"), "width")).toBe(ring);
    const size = px(rule(sheet, ".match-box .n"), "font-size");
    // 95% of the clear width: the number sits a little above the middle, where the circle
    // is narrower than its full width.
    for (const text of ["100%", "Low", "…", "?"]) {
      expect(textWidth(text, size), text).toBeLessThan(insideWidth(ring) * 0.95);
    }
  });

  it("puts 100% and Low in the same element, so both get the page's font and size", () => {
    const box = (covered) => renderToStaticMarkup(<MatchBox cov={{ covered, total: 3 }} job={{ id: 1, extractor_version: 1 }} />);
    expect(box(3)).toContain('class="n">100%<');
    expect(box(0)).toContain('class="n">Low<');
  });
});

describe("Save and Saved", () => {
  const job = { id: 7, title: "AI Engineer", company: "Acme", first_seen: "2026-12-12T08:00:00+00:00", url: "https://example.com/j/7" };
  const head = (saved) => renderToStaticMarkup(
    <Detail job={job} d={null} profile={null} saved={saved} onSave={() => {}} />);
  const word = (html) => html.match(/<span class="save-word">(.*?)<\/span><\/button>/)[1];

  it("lays both words in the button in either state, so it has the same width", () => {
    for (const saved of [false, true]) {
      expect(word(head(saved))).toContain(">Save<");
      expect(word(head(saved))).toContain(">Saved<");
    }
  });

  it("hides the word that isn't the state, and keeps the wording", () => {
    expect(word(head(false))).toMatch(/<span>Save<\/span><span class="off">Saved<\/span>/);
    expect(word(head(true))).toMatch(/<span class="off">Save<\/span><span>Saved<\/span>/);
  });

  it("stacks the two words in one cell and hides the other without taking its space away", () => {
    expect(css).toMatch(/\.save-word \{ display: inline-grid; justify-items: center; \}/);
    expect(css).toMatch(/\.save-word > span \{ grid-area: 1 \/ 1; \}/);
    expect(css).toMatch(/\.save-word > \.off \{ visibility: hidden; \}/);
  });
});
