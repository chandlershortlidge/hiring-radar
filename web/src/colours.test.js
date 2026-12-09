// HIR-736: one colour list, each colour named for its job, and five looks for every
// button. Chandler approved the quieter set on the design canvas on 9 Dec 2026; the rules
// are in docs/style.md. vitest has no layout engine, so this reads the stylesheet the way
// a browser would for one control (cssLooks.testutil.js) and checks the colours it paints.
import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { contrast, look, outsideColourList, paint, parseRules, rootVars } from "./cssLooks.testutil.js";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const vars = rootVars(css);

describe("the colour list", () => {
  it("names each colour for its job, with the values on the colour board", () => {
    expect(vars).toMatchObject({
      "--page": "#F7F6F7", "--card": "#FFFFFF", "--line": "#E4E0E3", "--line-strong": "#D6D1D5",
      "--text": "#221E21", "--action": "#5E3A66", "--action-hover": "#4C2F53", "--action-press": "#3A2440",
      "--data": "#221E21", "--data-2": "#B8B1B6", "--warn": "#D85A30", "--error": "#B3261E", "--highlight": "#FCDEA6",
    });
  });

  it("is the only place a colour is written: the rest of the sheet asks for a job", () => {
    const rest = outsideColourList(css);
    expect(rest.match(/#[0-9a-fA-F]{3,8}\b/g) || []).toEqual([]);
    expect(rest.match(/\b(rgba?|hsla?)\(/g) || []).toEqual([]);
    expect(rest.match(/:\s*(white|black|red|orange|green|blue|grey|gray)\b/gi) || []).toEqual([]);
  });

  it("has no second set: the older palette's names and the city page's own set are gone", () => {
    for (const name of ["--ground", "--paper", "--stone", "--warm-grey", "--ink", "--ink-2", "--plum", "--plum-tint",
      "--peach", "--coral", "--butter", "--cp-plum", "--cp-peach", "--cp-coral", "--cp-ink", "--cp-line"]) {
      expect(css).not.toContain(`${name}:`);
      expect(css).not.toContain(`var(${name})`);
    }
  });

  it("defines every colour a component asks for (a misspelt or removed name paints nothing)", () => {
    const dir = new URL("./", import.meta.url);
    const used = readdirSync(dir).filter((f) => /\.jsx?$/.test(f) && !/test/.test(f))
      .flatMap((f) => readFileSync(new URL(f, dir), "utf8").match(/var\(--[\w-]+\)/g) || []);
    // the list, plus the few local values a rule sets for its own children (--hue, --tint, --tick, --cols)
    const known = new Set([...Object.keys(vars), ...(css.match(/--[\w-]+(?=:)/g) || [])]);
    expect(used.length).toBeGreaterThan(0);
    for (const v of used) expect(known.has(v.slice(4, -1)), v).toBe(true);
    for (const v of css.match(/var\(--[\w-]+\)/g)) expect(known.has(v.slice(4, -1)), v).toBe(true);
  });

  it("keeps coral for one thing, the German-required warning", () => {
    const users = parseRules(css).filter((r) => Object.values(r.decls).some((v) => v.includes("var(--warn)")));
    expect(users.flatMap((r) => r.selectors)).toEqual([".detail .fact.warn"]);
  });

  it("draws data in near-black and grey, not plum: bars, compared cities, the open dot", () => {
    for (const sel of [".fill", ".fill.have", ".main.market .fill", ".cmp-row .cb.col-0 .fill", ".mk-skill .tr i", ".status i", ".token"]) {
      expect(look(css, [sel]).background, sel).toBe("var(--data)");
    }
    expect(look(css, [".cmp-row .cb.col-1 .fill"]).background).toBe("var(--data-2)");
    expect(look(css, [".token.col-1"]).background).toBe("var(--data-2)");
  });

  // HIR-737: the match ring is data, so near-black on a light track at every score; the
  // no-profile ring is the same ring in light greys. Never plum, red or green.
  it("draws the match ring near-black on a light track, and greyed out without a profile", () => {
    expect(look(css, [".match-box .ring .arc"]).stroke).toBe("var(--data)");
    expect(look(css, [".match-box .ring .track"]).stroke).toBe("var(--line)");
    expect(look(css, [".match-box.add .ring .arc"]).stroke).toBe("var(--line-strong)");
    expect(look(css, [".match-box.add .ring .track"]).stroke).toBe("var(--grid)");
    expect(look(css, [".match-box"]).background).toBeUndefined();
  });

  it("makes the New tag butter with near-black text", () => {
    const tag = paint(look(css, [".new-tag"]), vars);
    expect(tag.fill).toBe("#FCDEA6");
    expect(tag.text).toBe("#221E21");
  });

  it("gives every text colour on its own background at least 4.5:1", () => {
    for (const [text, ground] of [["--text", "--page"], ["--text-quiet", "--card"], ["--text-quiet", "--page"],
      ["--text-quiet", "--fill-press"], ["--text-quiet", "--selected"], ["--text-inverse", "--action"],
      ["--text-inverse", "--data"], ["--text-inverse", "--data-3"], ["--text", "--data-2"], ["--text", "--highlight"],
      ["--action", "--page"], ["--error", "--card"]]) {
      expect(contrast(vars[text], vars[ground]), `${text} on ${ground}`).toBeGreaterThanOrEqual(4.5);
    }
  });
});

// One entry per button on the site, by kind. `bases` is the selectors that style it,
// as a browser would stack them.
const KINDS = {
  main: [[".btn", ".btn.primary"], [".btn", ".btn.primary", ".btn.match-go"], [".btn", ".btn.apply"], [".btn", ".btn.cv-up"], [".btn", ".btn.show-jobs"], [".qb-go"], [".avatar"]],
  secondary: [[".btn"], [".btn", ".btn.add-profile"]],
  quiet: [[".btn", ".btn.save"], [".btn", ".btn.signin-way"], [".btn", ".btn.danger"], [".pill"], [".pill", ".pill.connect"],
    [".qb-btn"], [".fpill"], [".qchip"]],
  link: [["a"], [".btn", ".btn.ghost"], [".link-btn"], [".detail .link"], [".link.more"]],
};
const name = (bases) => bases[bases.length - 1];

describe("every button has its own hover look, and keeps readable text", () => {
  for (const [kind, buttons] of Object.entries(KINDS)) {
    describe(kind, () => {
      for (const bases of buttons) {
        it(`${name(bases)}: hover differs from normal, and every look reads at 4.5:1 or more`, () => {
          const normal = paint(look(css, bases), vars);
          const hover = paint(look(css, bases, ":hover"), vars);
          const pressed = paint(look(css, bases, ":active"), vars);
          expect(hover, "hover").not.toEqual(normal);
          expect(pressed, "pressed").not.toEqual(normal);
          for (const [state, p] of [["normal", normal], ["hover", hover], ["pressed", pressed]]) {
            expect(contrast(p.text, p.fill), `${state}: ${p.text} on ${p.fill}`).toBeGreaterThanOrEqual(4.5);
          }
        });
      }
    });
  }

  it("draws a main button solid plum with white text, one step darker on hover, two pressed", () => {
    const bases = [".btn", ".btn.show-jobs"];
    expect(paint(look(css, bases), vars)).toMatchObject({ fill: "#5E3A66", text: "#FFFFFF" });
    expect(paint(look(css, bases, ":hover"), vars)).toMatchObject({ fill: "#4C2F53", text: "#FFFFFF" });
    expect(paint(look(css, bases, ":active"), vars)).toMatchObject({ fill: "#3A2440", text: "#FFFFFF" });
  });

  it("dims a disabled button without fading its words below 4.5:1", () => {
    for (const bases of [[".btn", ".btn.show-jobs"], [".btn"], [".btn", ".btn.save"], [".qb-btn"], [".btn", ".btn.ghost"]]) {
      const off = look(css, bases, ":disabled");
      expect(off.opacity, name(bases)).toBeUndefined();
      const p = paint(off, vars);
      expect(p.text, name(bases)).toBe("#645C62");
      expect(contrast(p.text, p.fill), name(bases)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("shows keyboard focus as a plum ring on every control", () => {
    const focus = parseRules(css).find((r) => r.selectors.includes("button:focus-visible"));
    expect(focus.selectors).toEqual(expect.arrayContaining(["a:focus-visible", "input:focus-visible", "select:focus-visible"]));
    expect(focus.decls.outline).toBe("2px solid var(--focus)");
  });

  it("makes the peach and coral controls quiet: white with a grey edge", () => {
    for (const bases of [[".qb-btn"], [".pill", ".pill.connect"], [".btn", ".btn.save"]]) {
      const p = paint(look(css, bases), vars);
      expect(p.fill, name(bases)).toBe("#FFFFFF");
      expect(p.edge, name(bases)).toBe("#D6D1D5");
      expect(p.text, name(bases)).toBe("#221E21");
    }
  });
});
