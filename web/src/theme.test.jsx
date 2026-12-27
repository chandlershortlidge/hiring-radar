import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import ThemeButton from "./ThemeButton.jsx";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const block = (sel) => css.slice(css.indexOf(sel)).split("\n}\n")[0];
const names = (text) => new Set([...text.matchAll(/^\s*(--[\w-]+):/gm)].map((m) => m[1]));

// Dark mode (Chandler, 17 Dec): one block of new values for the same names.
describe("dark mode", () => {
  const light = names(block(":root {"));
  const dark = names(block(':root[data-theme="dark"] {'));
  // Tokens that stay the same in both themes on purpose: the photo's own colours, butter
  // and the text on it, the brand rule, the fonts, the shades that only sit on the photo.
  const fixed = new Set(["--highlight", "--on-highlight", "--on-photo", "--on-photo-quiet", "--photo-under", "--brand-gradient", "--hero-bg", "--sans", "--mono",
    "--photo-shade-in", "--photo-shade-mid", "--photo-shade-out", "--photo-text-shadow", "--hairline-on-dark", "--hover-on-dark", "--ring-on-dark"]);

  it("gives every other colour token a dark value", () => {
    const missing = [...light].filter((t) => !fixed.has(t) && !dark.has(t));
    expect(missing).toEqual([]);
  });

  it("only redefines tokens that exist in light mode", () => {
    expect([...dark].filter((t) => !light.has(t))).toEqual([]);
  });

  it("keeps the home headline and labels white on the photo in both themes", () => {
    expect(css).toMatch(/\.hero h1 \{[^}]*color: var\(--on-photo\)/);
    expect(css).toMatch(/\.qb-lbl \{[^}]*color: var\(--on-photo-quiet\)/);
  });

  it("keeps the home photo's backdrop dark in both themes, so it is not pale while the photo loads (HIR-1054)", () => {
    expect(css).toMatch(/\.hero \{[^}]*background: var\(--hero-bg\)/);
    expect(names(block(':root[data-theme="dark"] {')).has("--hero-bg")).toBe(false);
  });

  it("keeps the four header buttons on one line on a 320px phone, each at least 44 x 44px (HIR-1054)", () => {
    const narrow = css.slice(css.indexOf("@media (max-width: 380px) {")).split("\n}\n")[0];
    expect(narrow).toMatch(/\.hdr-actions \{ gap: 6px; \}/);
    // the profile pill shows only its 14px icon on a phone: without a minimum width it would be 36px wide
    expect(narrow).toMatch(/\.hdr-actions \.pill \{ padding: 0 10px; min-width: 44px; justify-content: center; \}/);
    expect(narrow).not.toMatch(/height/);
  });

  it("puts a moon in the header on first paint, labelled for screen readers", () => {
    const html = renderToStaticMarkup(createElement(ThemeButton));
    expect(html).toContain('class="theme-btn"');
    expect(html).toContain('aria-label="Dark mode"');
  });
});
