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

const px = (v) => parseFloat(v) || 0; // "auto" counts as 0
const touch = parseRules(mediaBody(css, "pointer: coarse") || "");
const declsFor = (sel) => Object.assign({}, ...touch.filter((r) => r.selectors.includes(sel)).map((r) => r.decls));
const tall = (d) => Math.max(px(d["min-height"]), px(d.height));

// HIR-1051: on a phone the More menu is taller than the screen; its footer, with Done, is
// pinned to the bottom of the sheet so Done shows as soon as it opens.
describe("the filter menus' Done on a phone (HIR-1051)", () => {
  const phone = parseRules(mediaBody(css, "max-width: 720px") || "");
  const phoneDecls = (sel) => Object.assign({}, ...phone.filter((r) => r.selectors.includes(sel)).map((r) => r.decls));

  it("the menu's footer sticks to the bottom of the scrolling sheet, on a background of its own", () => {
    const foot = phoneDecls(".qmenu-foot");
    expect(foot.position).toBe("sticky");
    expect(foot.bottom).toBe("0");
    expect(foot.background).toBeTruthy();
    expect(phoneDecls(".qmenu-pop")["overflow-y"]).toBe("auto");
  });
});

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

  it.each([".fit-line.has-x", ".jobs-head.city .r", ".jobs-head .jobs-chips", ".sel-band"])(
    "wrapped chips in %s sit 18px apart, twice the ✕'s reach past a chip", (sel) => {
      const chip = parseRules(css).find((r) => r.selectors.includes(".chip-filter"));
      const reach = (tall(declsFor(".chip-filter button")) - px(chip.decls.height)) / 2;
      expect(px(declsFor(sel)["row-gap"])).toBeGreaterThanOrEqual(2 * reach);
    });

  // HIR-1163: the line with no ✕ ("You have 4 of 15 · missing …") keeps its 4px rows.
  it("the skills line without chips to remove gets no wider gap", () => {
    expect(declsFor(".fit-line")["row-gap"]).toBeUndefined();
    expect(declsFor(".fit-line").gap).toBeUndefined();
  });

  // HIR-1051: controls that only show once a visitor does something.
  it.each([
    ".qmenu-foot .qdone", ".btn.ghost.clear-filters", ".btn.ghost.pane-back", ".btn.ghost.clear", ".undo-bar .link",
    ".btn.apply", ".btn.save", ".btn.add-profile", ".btn.read-more", ".btn.match-go", ".detail .skills .chip", ".drawer .chip", ".detail .meta a", ".link.more", ".match-box .match-side .how",
    ".skillbox .chip-add", ".opt", ".field input", ".field select",
  ])("%s is at least 44px tall, and grows its own box rather than reaching past it", (sel) => {
    const d = declsFor(sel);
    expect(tall(d)).toBeGreaterThanOrEqual(44);
    expect(d.margin, `${sel} margin`).toBeUndefined();
  });

  it.each([".undo-bar .x", ".drawer-head .x"])("%s (Dismiss, the profile panel's Close) is 44px square", (sel) => {
    const d = declsFor(sel);
    expect(px(d.width)).toBeGreaterThanOrEqual(44);
    expect(px(d.height)).toBeGreaterThanOrEqual(44);
  });

  // Review of HIR-1051: the "German is a plus" chip is a span, not a button; a rule on
  // button chips left it 30px tall in a row of 44px ones.
  it("every chip in the open job's skills, the German one included, gets the same touch height", () => {
    // Each chip as the open job draws it: its own classes, then its ancestors' (innermost first).
    const chips = {
      "a skill (a button)": [["chip", "have"], ["chips"], ["sec", "skills"], ["detail"]],
      "one of a group of alternatives": [["chip"], ["chip-group"], ["chips"], ["sec", "skills"], ["detail"]],
      "German is a plus (a span)": [["chip"], ["chips"], ["sec", "skills"], ["detail"]],
    };
    const has = (classes, part) => part.split(".").filter(Boolean).every((c) => classes.includes(c));
    // descendant selectors of class names only: the last part matches the chip, the others
    // its ancestors, in order
    const matches = (sel, [own, ...up]) => {
      const parts = sel.trim().split(/\s+/);
      if (parts.some((x) => !x.startsWith("."))) return false;
      if (!has(own, parts.at(-1))) return false;
      let i = 0;
      for (const part of parts.slice(0, -1).reverse()) {
        while (i < up.length && !has(up[i], part)) i++;
        if (i++ >= up.length) return false;
      }
      return true;
    };
    const tallSels = touch.filter((r) => px(r.decls["min-height"]) >= 44).flatMap((r) => r.selectors);
    for (const [name, el] of Object.entries(chips)) {
      expect(tallSels.some((sel) => matches(sel, el)), name).toBe(true);
    }
  });

  it("a language chip's ✕ is 44px square, and its side margins give back what it grew", () => {
    const d = declsFor(".x-chip");
    expect(px(d.width)).toBeGreaterThanOrEqual(44);
    expect(px(d.height)).toBeGreaterThanOrEqual(44);
    const base = parseRules(css).find((r) => r.selectors.includes(".x-chip"));
    expect(px(d.width) + 2 * px(d.margin.split(/\s+/)[1])).toBeLessThanOrEqual(px(base.decls.width));
  });

  it("Undo is at least 44px wide: its word is about 33px, its side padding makes up the rest", () => {
    expect(px(declsFor(".undo-bar .link").padding.split(/\s+/)[1]) * 2 + 33).toBeGreaterThanOrEqual(44);
  });

  it("the block is the last thing in the sheet, so it wins over the rules it raises", () => {
    expect(css.lastIndexOf("@media (pointer: coarse)")).toBeGreaterThan(css.lastIndexOf("@media (max-width"));
  });
});

// HIR-1163: on a phone More's footer is pinned to the bottom of the sheet; a field reached
// with Tab stopped under it. The sheet keeps room for the whole footer when it scrolls.
describe("the More sheet on a phone", () => {
  const phone = parseRules(mediaBody(css, "max-width: 720px") || "");
  const phoneDecls = (sel) => Object.assign({}, ...phone.filter((r) => r.selectors.includes(sel)).map((r) => r.decls));
  it("leaves room under a focused field for the pinned footer and its 44px Done", () => {
    const foot = phoneDecls(".qmenu-foot");
    expect(foot.position).toBe("sticky");
    const footTall = px(declsFor(".qmenu-foot .qdone").height) + 8 + px(foot["padding-bottom"]) + 6 + 1;
    expect(px(phoneDecls(".qmenu-pop")["scroll-padding-bottom"])).toBeGreaterThanOrEqual(footTall);
  });
});

// HIR-1146: at 320px wide, Apply, Save and Archive overflowed .pane because .pane-acts had
// flex-wrap: nowrap and "Apply ↗" wrapped onto two lines.
describe("the open job's action buttons on a narrow phone (HIR-1146)", () => {
  const phone = parseRules(mediaBody(css, "max-width: 720px") || "");
  const phoneDecls = (sel) => Object.assign({}, ...phone.filter((r) => r.selectors.includes(sel)).map((r) => r.decls));

  it("allows .pane-acts to wrap on a phone so buttons stay inside .pane", () => {
    expect(phoneDecls(".pane-acts")["flex-wrap"]).toBe("wrap");
  });

  it("keeps Apply ↗ on a single line", () => {
    const baseApply = Object.assign({}, ...parseRules(css).filter((r) => r.selectors.includes(".btn.apply")).map((r) => r.decls));
    expect(baseApply["white-space"]).toBe("nowrap");
  });
});

