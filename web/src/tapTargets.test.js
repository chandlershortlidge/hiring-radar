// HIR-800: on a touch screen every control on the city pages needs a tap area of at least
// 44 x 44px. These were smaller on a phone (measured at 390px wide): "Add skill" and its
// list, the ✕ on skill chips and on compared cities, the city list's Close, "Add your
// profile…", the Saved / Archived pills, a row's Archive, the Jobs tab, and the footer links.
//
// vitest has no layout engine, so this checks the stylesheet: one touch-screen block raises
// each of them to 44px, and the chips keep the size they had (the ✕ grows by an invisible
// negative margin). The sizes were measured in Chrome with touch on before merging.
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { parseRules } from "./cssLooks.testutil.js";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");

function mediaBody(sheet, query) {
  const start = sheet.indexOf(`@media (${query})`);
  if (start < 0) return null;
  const open = sheet.indexOf("{", start);
  let depth = 0;
  for (let i = open; i < sheet.length; i++) {
    if (sheet[i] === "{") depth++;
    else if (sheet[i] === "}" && --depth === 0) return sheet.slice(open + 1, i);
  }
  return null;
}

const px = (v) => (v ? parseFloat(v) : 0);
const touch = parseRules(mediaBody(css, "pointer: coarse") || "");
const declsFor = (sel) => Object.assign({}, ...touch.filter((r) => r.selectors.includes(sel)).map((r) => r.decls));
const tall = (d) => Math.max(px(d["min-height"]), px(d.height));

describe("tap areas on a touch screen (HIR-800)", () => {
  it("there is a touch-screen block", () => {
    expect(touch.length).toBeGreaterThan(0);
  });

  it.each([
    ".chip-filter button", ".token button", ".for-agents a", ".pop-search .esc",
  ])("%s is at least 44px wide and tall", (sel) => {
    const d = declsFor(sel);
    expect(tall(d), `${sel} height`).toBeGreaterThanOrEqual(44);
    expect(Math.max(px(d["min-width"]), px(d.width)), `${sel} width`).toBeGreaterThanOrEqual(44);
  });

  it.each([
    ".chip-add", ".qcount .link", ".saved-toggle", ".skill-pop .inp", ".skill-pop .pop-row", ".row-archive",
  ])("%s is at least 44px tall (it is already wider)", (sel) => {
    expect(tall(declsFor(sel))).toBeGreaterThanOrEqual(44);
  });

  it("the Jobs tab is at least 44px wide (every tab is already 44px tall)", () => {
    expect(px(declsFor(".tabs a")["min-width"])).toBeGreaterThanOrEqual(44);
    const base = parseRules(css).find((r) => r.selectors.includes(".tabs a"));
    expect(px(base.decls["min-height"])).toBeGreaterThanOrEqual(44);
  });

  it("a skill chip keeps its height: the ✕'s extra height is taken back by its margins", () => {
    const chip = parseRules(css).find((r) => r.selectors.includes(".chip-filter"));
    const d = declsFor(".chip-filter button");
    const [vert] = d.margin.split(/\s+/);
    expect(tall(d) + 2 * px(vert)).toBeLessThanOrEqual(px(chip.decls.height));
  });

  // HIR-1047: those 44px areas reached over their neighbours. The browser test (the robot
  // visitor's phone run) measures it; this keeps the two rules that prevent it.
  it("a row with Archive keeps room for two title lines, so Archive's area ends above the match pill", () => {
    expect(declsFor(".row.can-archive .ti")["min-height"]).toBe("calc(2 * 1.35em)");
  });

  it.each([".fit-line", ".jobs-head.city .r", ".jobs-head .jobs-chips", ".sel-band"])(
    "wrapped chips in %s sit 18px apart, twice the ✕'s reach past a chip", (sel) => {
      const chip = parseRules(css).find((r) => r.selectors.includes(".chip-filter"));
      const reach = (tall(declsFor(".chip-filter button")) - px(chip.decls.height)) / 2;
      expect(px(declsFor(sel)["row-gap"])).toBeGreaterThanOrEqual(2 * reach);
    });

  it("the block is the last thing in the sheet, so it wins over the rules it raises", () => {
    expect(css.lastIndexOf("@media (pointer: coarse)")).toBeGreaterThan(css.lastIndexOf("@media (max-width"));
  });
});
