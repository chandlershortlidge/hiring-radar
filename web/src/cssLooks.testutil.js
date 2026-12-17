// Test helper (HIR-736): reads styles.css the way a browser would for one control, without a
// layout engine. It finds every rule that styles a selector in a given state (normal,
// :hover, :active, :disabled), applies them in specificity order, and resolves the
// colour variables from the one colour list in :root. Media blocks are skipped: the
// looks under test are the same at every width.

const stripComments = (css) => css.replace(/\/\*[\s\S]*?\*\//g, "");

// Top-level rules only: { selectors, decls, order }. @media and other at-rules are skipped.
export function parseRules(css) {
  const src = stripComments(css);
  const rules = [];
  let i = 0;
  while (i < src.length) {
    const open = src.indexOf("{", i);
    if (open < 0) break;
    const head = src.slice(i, open).trim();
    if (head.startsWith("@")) {
      let depth = 1, j = open + 1;
      while (j < src.length && depth) { if (src[j] === "{") depth++; else if (src[j] === "}") depth--; j++; }
      i = j;
      continue;
    }
    const close = src.indexOf("}", open);
    const decls = {};
    for (const part of src.slice(open + 1, close).split(";")) {
      const at = part.indexOf(":");
      if (at > 0) decls[part.slice(0, at).trim()] = part.slice(at + 1).trim();
    }
    rules.push({ selectors: head.split(",").map((s) => s.trim()), decls, order: rules.length });
    i = close + 1;
  }
  return rules;
}

export function rootVars(css) {
  const root = parseRules(css).find((r) => r.selectors.includes(":root"));
  return Object.fromEntries(Object.entries(root.decls).filter(([k]) => k.startsWith("--")));
}

// The part of the sheet outside the colour list, comments removed. The list is the :root
// block and, since dark mode (17 Dec), the dark block that gives the same names new values.
export function outsideColourList(css) {
  let src = stripComments(css);
  for (const open of [":root {", ':root[data-theme="dark"] {']) {
    const start = src.indexOf(open);
    if (start >= 0) src = src.slice(0, start) + src.slice(src.indexOf("}", start) + 1);
  }
  return src;
}

const specificity = (sel) => {
  let s = sel.replace(/:not\(([^)]*)\)/g, " $1");
  const attrs = (s.match(/\[[^\]]*\]/g) || []).length;
  s = s.replace(/\[[^\]]*\]/g, "");
  const classes = (s.match(/\.[\w-]+/g) || []).length + (s.match(/:(?!:)[\w-]+/g) || []).length;
  const elements = (s.replace(/[.:][\w-]+/g, "").match(/[a-z][\w-]*/gi) || []).length;
  return attrs * 1000 + classes * 1000 + elements;
};

const STATES = [":hover", ":active", ":disabled", ":focus-visible"];
const bare = (sel) => STATES.reduce((s, p) => s.split(p).join(""), sel.replace(/:not\([^)]*\)/g, "").replace(/\[aria-expanded="true"\]/g, ""));
const outsideNot = (sel) => sel.replace(/:not\([^)]*\)/g, "");

// The declarations a control carries in one state: rules for its plain selectors, plus,
// for a state, the rules naming that state on those selectors (":hover:not(:disabled)"
// counts as hover). Later and more specific rules win, as in a browser.
export function look(css, bases, state = null) {
  const hits = [];
  for (const rule of parseRules(css)) {
    for (const sel of rule.selectors) {
      const plain = bases.includes(sel);
      const inState = state && outsideNot(sel).includes(state) && bases.includes(bare(sel))
        && STATES.filter((p) => p !== state).every((p) => !outsideNot(sel).includes(p));
      if (plain || inState) hits.push({ spec: specificity(sel), order: rule.order, decls: rule.decls });
    }
  }
  hits.sort((a, b) => a.spec - b.spec || a.order - b.order);
  return Object.assign({}, ...hits.map((h) => h.decls));
}

export function resolve(value, vars) {
  let v = (value || "").trim();
  for (let n = 0; n < 10 && /var\(--/.test(v); n++) v = v.replace(/var\((--[\w-]+)\)/g, (_, name) => vars[name] ?? "");
  return v.trim();
}

const isColour = (v) => /^#[0-9a-f]{6}$/i.test(v) || v === "transparent";

// The colours a look paints: fill, edge and text. A missing or transparent fill is the
// white card the control sits on.
export function paint(decls, vars) {
  const pick = (...vals) => vals.map((v) => resolve(v, vars)).map((v) => v.split(/\s+/).find(isColour)).find(Boolean);
  const fill = pick(decls["background-color"], decls.background);
  const edge = pick(decls["border-color"], decls.border);
  const text = pick(decls.color);
  return {
    fill: !fill || fill === "transparent" ? vars["--card"] : fill,
    edge: edge || null,
    text: text || vars["--text"],
    underline: decls["text-decoration-thickness"] || null,
  };
}

const luminance = (hex) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};

export function contrast(a, b) {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
