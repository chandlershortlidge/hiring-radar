// HIR-659: the city list on a phone showed only its counts. The list sat on the home page's
// photo, whose text is white, and inherited that colour, so every city name was white on
// the list's white ground. And a touch screen was shown keyboard hints ("esc", "↑↓ to move").
//
// vitest draws nothing, so the colour is held where it is set: the list's own rule in the
// stylesheet. The tap itself is checked in a real browser with a touch screen
// (e2e/site-watch.spec.js, "the city list on a touch screen").
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const src = readFileSync(new URL("./CityPicker.jsx", import.meta.url), "utf8");
const rule = (sel) => (css.match(new RegExp(`^\\${sel} \\{([^}]*)\\}`, "m")) || [])[1] || "";

describe("the city list", () => {
  it("sets its own text colour, so it reads the same over the photo as anywhere else", () => {
    expect(rule(".pop")).toContain("background: var(--paper)");
    expect(rule(".pop")).toContain("color: var(--ink)");
  });

  it("hides the keyboard hints on a touch screen and shows Close in place of esc", () => {
    const touch = css.slice(css.indexOf("@media (hover: none)"));
    expect(css).toContain("@media (hover: none)");
    expect(touch).toMatch(/\.pop \.kbd-only \{ display: none; \}/);
    expect(touch).toMatch(/\.pop \.touch-only \{ display: inline; \}/);
    expect(src).toContain('<span className="dim kbd-only">↑↓ to move · ↵ to select</span>');
    expect(src).toContain('<span className="kbd-only">esc</span><span className="touch-only">Close</span>');
  });
});
