// HIR-867: iPhone Safari zooms the page in when a text box whose text is under 16px gets
// focus, and stays zoomed. The fix is one rule in the phone block raising every input,
// select and textarea to 16px, marked important so the boxes that set their own size
// (the sign-in email box at 14px, the picker search at 15px) are raised too.
//
// vitest has no layout engine, so this checks the stylesheet itself: the phone rule exists
// and wins over every other size, the desktop sizes are untouched, and the page still lets
// people pinch-zoom (the fix is not "turn zoom off").
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { parseRules } from "./cssLooks.testutil.js";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");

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

const FIELDS = ["input", "select", "textarea"];
const isField = (sel) => FIELDS.some((f) => new RegExp(`(^|[\\s>+~])${f}([.:\\[]|$)`).test(sel));
const px = (v) => parseFloat(v);

describe("text boxes on a phone (HIR-867)", () => {
  const phone = parseRules(mediaBody(css, "max-width: 720px"));

  it("the phone block sets every input, select and textarea to 16px, important", () => {
    const rule = phone.find((r) => FIELDS.every((f) => r.selectors.includes(f)));
    expect(rule, "no phone rule names input, select and textarea").toBeTruthy();
    expect(rule.decls["font-size"]).toBe("16px !important");
  });

  it("no phone rule sets a text box below 16px with important (it would beat the fix)", () => {
    for (const r of phone) {
      if (!r.selectors.some(isField)) continue;
      const fs = r.decls["font-size"];
      if (fs && fs.includes("!important")) expect(px(fs)).toBeGreaterThanOrEqual(16);
    }
  });

  it("nothing outside the phone block sizes a text box with important", () => {
    // an important size elsewhere would tie with the phone rule and could win on order
    for (const r of parseRules(css)) {
      if (!r.selectors.some(isField)) continue;
      for (const [k, v] of Object.entries(r.decls)) {
        if (k === "font-size" || k === "font") expect(v).not.toMatch(/!important/);
      }
    }
  });

  it("desktop sizes are as they were", () => {
    const top = parseRules(css);
    const base = top.find((r) => r.selectors.includes("button") && r.selectors.includes("input"));
    expect(base.decls["font-size"]).toBe("13px");
    const signin = top.find((r) => r.selectors.includes(".signin-email input"));
    expect(signin.decls["font-size"]).toBe("14px");
  });

  it("the page still allows zoom", () => {
    const meta = html.match(/<meta[^>]*name="viewport"[^>]*>/)[0];
    expect(meta).not.toMatch(/maximum-scale|user-scalable\s*=\s*no/);
  });
});
