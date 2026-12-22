import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { look, resolve } from "./cssLooks.testutil.js";

// Night mode (HIR-555): text stays readable in both themes. WCAG AA asks 4.5:1 for normal
// text; every pair below is text the site actually draws on that fill (styles.css). The
// borders and the coral "German required" edge are not text, so they are not listed.
const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const block = (sel) => css.slice(css.indexOf(sel)).split("\n}\n")[0];
const hexes = (text) => Object.fromEntries([...text.matchAll(/(--[\w-]+):\s*(#[0-9A-Fa-f]{6})\b/g)].map((m) => [m[1], m[2]]));
const light = hexes(block(":root {"));
const dark = { ...light, ...hexes(block(':root[data-theme="dark"] {')) };

const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// [text token, the fills it is drawn on]
const TEXT_ON = [
  ["--text", ["--page", "--card", "--fill-hover", "--fill-press", "--selected", "--action-soft"]],
  ["--text-quiet", ["--page", "--card", "--fill-hover", "--fill-press", "--selected"]],
  ["--action", ["--page", "--card", "--fill-hover", "--action-soft", "--selected"]],
  ["--action-press", ["--card", "--fill-press"]],
  ["--text-inverse", ["--action", "--action-hover", "--action-press", "--data"]],
  ["--text-inverse-quiet", ["--data"]],
  ["--error", ["--page", "--card", "--fill-press"]],
  ["--on-highlight", ["--highlight"]],
];

describe("text contrast meets WCAG AA (4.5:1) in both themes", () => {
  for (const [theme, t] of [["light", light], ["dark", dark]]) {
    for (const [fg, bgs] of TEXT_ON) {
      for (const bg of bgs) {
        it(`${theme}: ${fg} on ${bg}`, () => {
          expect(t[fg], `${fg} has no hex value`).toBeTruthy();
          expect(t[bg], `${bg} has no hex value`).toBeTruthy();
          expect(ratio(t[fg], t[bg])).toBeGreaterThanOrEqual(4.5);
        });
      }
    }
  }

  it("the ratio sum is right: black on white is 21:1", () => {
    expect(ratio("#000000", "#FFFFFF")).toBeCloseTo(21, 5);
  });
});

describe("empty match-ring placeholder contrast meets WCAG AA (4.5:1) in both themes (HIR-1113)", () => {
  // Desktop draws the ring on --page; phones draw it on --card at 14px (needs 4.5:1, not 3:1).
  for (const sel of [".match-box.none .n", ".match-box.add .n"]) {
    const color = look(css, [".match-box .n", sel]).color;
    for (const [theme, t] of [["light", light], ["dark", dark]]) {
      for (const bg of ["--page", "--card"]) {
        it(`${theme}: ${sel} (${color}) on ${bg}`, () => {
          const fg = resolve(color, t);
          expect(fg, `${sel} color "${color}" did not resolve to a hex colour`).toMatch(/^#[0-9A-Fa-f]{6}$/);
          expect(t[bg], `${bg} has no hex value`).toBeTruthy();
          expect(ratio(fg, t[bg])).toBeGreaterThanOrEqual(4.5);
        });
      }
    }
  }
});
