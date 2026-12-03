// HIR-285: the look Chandler chose (colours 14 Nov, layout 17 Nov), held to the pieces
// that carry it. The rules themselves are in docs/style.md.
//
// vitest has no layout engine, so nothing here measures a pixel. It holds the numbers the
// new parts print, the states they draw, and the one rule a stylesheet can be read for:
// colours come from the palette's variables.
import { describe, it, expect, vi } from "vitest";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import App from "./App.jsx";
import FitLine, { cityFit } from "./FitLine.jsx";
import SkillChart from "./SkillChart.jsx";
import FilterPills, { germanLabel, seniorityLabel } from "./FilterPills.jsx";
import { HeroChart, Tagline, heroFacts, heroPlace, heroRoles } from "./HomeHero.jsx";
import { CLAUDE_INSTALL_URL, ConnectPill, ConnectStrip, PROVIDER_DOCS } from "./ConnectClaude.jsx";
import { matchBand } from "./profile.js";
import { placeBySlug } from "./format.js";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const firstPaint = (pathname) => {
  vi.stubGlobal("window", { location: { pathname, search: "", hash: "" } });
  try { return renderToStaticMarkup(<App />); } finally { vi.unstubAllGlobals(); }
};

// Chart rows as /api/skills sends them: most asked for first.
const row = (id, count, by_city = {}) => ({ skill_id: id, display: id.toUpperCase(), count, by_city });
const ROWS = Array.from({ length: 20 }, (_, i) => row(`s${i + 1}`, 100 - i * 5));

describe("the palette", () => {
  it("is the one Chandler chose", () => {
    for (const [name, hex] of [["ground", "#F9F7F5"], ["stone", "#EEE8E1"], ["warm-grey", "#D0C3B7"], ["ink", "#1F1A1C"],
      ["ink-2", "#6B5F63"], ["plum", "#603C5F"], ["plum-tint", "#CFC4CF"], ["peach", "#FAB995"], ["coral", "#F38155"], ["butter", "#FCDEA6"]]) {
      expect(css).toContain(`--${name}: ${hex};`);
    }
  });

  it("is the only place a colour is written: the rest of the sheet uses the variables", () => {
    // Left out: the palette itself, and the skill tree's three branch hues, which are a
    // recorded decision of their own and are not on the page.
    const rest = css.slice(css.indexOf("* { box-sizing")).split("\n").filter((l) => !/tree|swatch|#3987e5/.test(l)).join("\n");
    const hexes = (rest.match(/#[0-9a-fA-F]{3,8}\b/g) || []).filter((h) => h.toLowerCase() !== "#fff");
    expect(hexes).toEqual([]);
  });

  it("never fills with coral, and draws a missing skill as a colour, not a pattern", () => {
    expect(css).not.toMatch(/background(-color)?:\s*var\(--coral\)/);
    expect(css).toMatch(/\.fill\.gap \{ background: var\(--plum-tint\); \}/);
    expect(css).not.toContain("repeating-linear-gradient(135deg");
  });

  it("uses the brand gradient once, for the rule under the header", () => {
    expect(css.match(/var\(--brand-gradient\)/g)).toHaveLength(1);
    expect(firstPaint("/")).toContain('class="brand-rule"');
  });
});

describe("the home page's headline and chart", () => {
  const data = { family: null, city_totals: { Berlin: 100, Munich: 10 }, skills: [
    row("python", 0, { Berlin: 67, Munich: 5 }), row("agents", 0, { Berlin: 29 }), row("llms", 0, { Berlin: 41 }),
  ] };

  it("leads with Berlin for a first visit, and with the market last looked at after that", () => {
    expect(heroPlace([]).name).toBe("Berlin");
    expect(heroPlace(["munich", "berlin"]).name).toBe("Munich");
  });

  it("skips All of Germany and places we no longer have: neither has numbers of its own", () => {
    expect(heroPlace(["all-germany", "hamburg"]).name).toBe("Hamburg");
    expect(heroPlace(["atlantis"]).name).toBe("Berlin");
  });

  it("ranks the chart's skills, most asked for first, with that market's own shares", () => {
    const { top, open, roles } = heroFacts(data, { Berlin: 120 }, placeBySlug("berlin"));
    expect(open).toBe(120);
    expect(roles).toBe("AI & data jobs");
    expect(top.map((s) => [s.name, s.pct])).toEqual([["PYTHON", 67], ["LLMS", 41], ["AGENTS", 29]]);
  });

  it("says which roles the numbers are for once a job family is chosen", () => {
    expect(heroRoles("ml-engineer")).toBe("ML Engineer jobs");
    const facts = heroFacts({ ...data, family: "ml-engineer" }, { Berlin: 120 }, placeBySlug("berlin"));
    expect(facts.roles).toBe("ML Engineer jobs");
    expect(facts.open).toBe(100); // the family's own count, not every role's
  });

  // HIR-474: the headline is the site's tagline, with "actually" marked; the numbers
  // headline, the line above it and the grey line under it are gone.
  it("leads with the tagline, as the page's one h1, and none of the removed lines", () => {
    expect(renderToStaticMarkup(<Tagline />)).toBe("<h1>See what skills employers <mark>actually</mark> want.</h1>");
    const html = firstPaint("/");
    expect(html).toContain("See what skills employers <mark>actually</mark> want.");
    expect(html.match(/<h1/g)).toHaveLength(1);
    expect(html).not.toContain('class="eyebrow"');
    expect(html).not.toContain("Live skill demand from every open");
    expect(html).not.toContain("What are employers actually asking for?"); // the old headline before numbers
  });

  it("links the chart to that market's full page, keeping the job family", () => {
    const top = [{ name: "Python", pct: 67 }, { name: "LLMs", pct: 41 }];
    const html = renderToStaticMarkup(<HeroChart place={placeBySlug("berlin")} family="ml-engineer" top={top} open={271} onOpen={() => {}} />);
    expect(html).toContain('href="/berlin/ml-engineer"');
    expect(html).toContain("Open the full Berlin chart and its 271 jobs");
    expect(html).toContain("width:83.75%"); // 67 on a scale that ends at 80
  });

  it("says the chart is loading, not that the market is empty, before the numbers arrive", () => {
    const at = (loading) => renderToStaticMarkup(<HeroChart place={placeBySlug("berlin")} top={[]} open={0} loading={loading} onOpen={() => {}} />);
    expect(at(true)).toContain("Loading the chart");
    expect(at(false)).toContain("No jobs here yet");
  });

  it("starts the pickers on the lead market, so View jobs is one press away", () => {
    const html = firstPaint("/");
    expect(html).toMatch(/<button[^>]*class="qb-btn"[^>]*>Berlin</);
    expect(html).not.toContain("Pick a city");
  });

  // Chandler, 1 Dec: the home page is the tagline and the search box only, centred on a
  // photo. Each picker sits under a label that reads as a sentence, View jobs beside them;
  // no compare link (a comparison starts from a city page), no chart, no market grid.
  it("puts View jobs beside the labelled pickers, with nothing else on the page", () => {
    const html = firstPaint("/");
    expect(html).toMatch(/<label class="qb-lbl" for="qb-family">Find a job as<\/label><select id="qb-family"/);
    expect(html).toMatch(/<span class="qb-lbl">in<\/span><div class="picker"/);
    expect(html).toMatch(/<div class="qb">.*<button type="button" class="qb-go">View jobs →<\/button><\/div>/s);
    expect(html).not.toContain("or compare with another city");
    expect(html).not.toContain("+ Compare with…");
    expect(html).not.toContain('class="hero-chart"');
    expect(html).not.toContain('class="market-row"');
    expect(html).not.toContain('class="mcp-wrap"');
  });

  it("keeps the dashed compare picker, and no View jobs, on a city page", () => {
    const html = firstPaint("/berlin");
    expect(html).toContain("+ Compare with…");
    expect(html).not.toContain("View jobs");
    expect(html).not.toContain("or compare with another city");
  });

  it("styles View jobs plum with white text, and the hero as a shaded photo with a white headline", () => {
    expect(css).toMatch(/\.qb-go \{[^}]*height: 56px;[^}]*background: var\(--plum\); color: #fff;/);
    expect(css).toMatch(/\.qbar\.landing \.qb-btn \{ height: 56px;/);
    expect(css).toMatch(/\.hero \{[^}]*url\(\/hero\.webp\)/);
    expect(css).toMatch(/\.hero::before \{[^}]*radial-gradient/);
    expect(css).toMatch(/\.hero h1 \{[^}]*color: var\(--paper\); text-shadow:/);
    expect(css).toMatch(/\.hero h1 mark \{[^}]*text-decoration-color: var\(--coral\)/);
  });
});

describe("the fit line on a city page", () => {
  const profile = { skills: ["s1", "s2", "s4", "s17"] };

  it("counts the profile against the 15 most-asked-for skills, not the whole chart", () => {
    const f = cityFit(profile, ROWS, 200);
    expect([f.have, f.of]).toEqual([3, 15]); // s17 is in the profile but outside the top 15
  });

  it("names the three biggest gaps, most asked for first, with their share of jobs", () => {
    expect(cityFit(profile, ROWS, 200).gaps).toEqual([
      { id: "s3", name: "S3", pct: 45 }, { id: "s5", name: "S5", pct: 40 }, { id: "s6", name: "S6", pct: 38 },
    ]);
  });

  it("says how many skills there are when the market has fewer than 15", () => {
    const f = cityFit(profile, ROWS.slice(0, 4), 200);
    expect([f.have, f.of]).toEqual([3, 4]);
    expect(f.gaps.map((g) => g.id)).toEqual(["s3"]);
  });

  it("names no gap when the profile has them all", () => {
    expect(cityFit({ skills: ["s1", "s2"] }, ROWS.slice(0, 2), 10)).toEqual({ have: 2, of: 2, gaps: [] });
  });

  // HIR-411: the headline band is gone; the gaps are one small line inside the chart card.
  const data = { total: 200, skills: ROWS };
  const chart = (props) => renderToStaticMarkup(<SkillChart data={data} selected={[]} onSelect={() => {}} {...props} />);
  // The line's buttons, as React elements, so a click can be made without a browser.
  const chips = (props) => {
    const line = FitLine({ profile, data, ...props });
    return [line.props.children].flat(Infinity).filter((c) => c?.type === "button");
  };

  it("is one line of gap chips and a short count, with no headline", () => {
    const html = renderToStaticMarkup(<FitLine profile={profile} data={data} />);
    expect(html).toMatch(/^<div class="gaps"><span>Gaps:<\/span><button /);
    expect(html.match(/<button /g)).toHaveLength(3);
    expect(html).toContain('>S3 <span class="mono">45%</span></button>');
    expect(html).toContain('<span class="gaps-count">3 of 15 in your profile</span>');
    expect(html).not.toMatch(/You have|<h2|<mark|eyebrow/);
  });

  it("sits inside the chart card, after the find box and before the bars", () => {
    const html = chart({ profile, gaps: true });
    const [find, line, bars] = ['class="chart-find"', 'class="gaps"', 'class="bars-head"'].map((s) => html.indexOf(s));
    expect(find).toBeGreaterThan(-1);
    expect(line).toBeGreaterThan(find);
    expect(bars).toBeGreaterThan(line);
  });

  it("filters the jobs as a click on that skill's bar does", () => {
    const onSelect = vi.fn();
    const [first, second] = chips({ onSelect });
    first.props.onClick({ shiftKey: false, metaKey: false });
    second.props.onClick({ shiftKey: true, metaKey: false });
    expect(onSelect.mock.calls).toEqual([["s3", false], ["s5", true]]);
  });

  it("shows a chip as active while its skill is filtering the jobs", () => {
    expect(chips({ selected: ["s5"] }).map((c) => c.props["aria-pressed"])).toEqual([false, true, false]);
    expect(css).toMatch(/\.gap-chip\[aria-pressed="true"\]\s*\{/);
  });

  it("says only the count when the profile has all of the top skills", () => {
    const html = renderToStaticMarkup(<FitLine profile={{ skills: ["s1", "s2"] }} data={{ total: 10, skills: ROWS.slice(0, 2) }} />);
    expect(html).toBe('<div class="gaps"><span class="gaps-count">2 of 2 in your profile</span></div>');
  });

  it("is not shown without profile skills, or before the chart's numbers are in", () => {
    for (const [p, d] of [[null, data], [{ skills: [] }, data], [profile, null], [profile, { total: 0, skills: [] }]]) {
      expect(renderToStaticMarkup(<FitLine profile={p} data={d} />)).toBe("");
    }
  });

  it("leaves the chart card as it was with no profile, and off a single city's page", () => {
    expect(chart({ gaps: true })).toBe(chart({}));
    expect(chart({ profile: { skills: [] }, gaps: true })).toBe(chart({ profile: { skills: [] } }));
    expect(chart({ profile })).not.toContain('class="gaps"');
  });

  it("has left no headline band on the page or in the stylesheet", () => {
    expect(firstPaint("/berlin")).not.toMatch(/fitline|You have/);
    expect(css).not.toContain("fitline");
  });
});

describe("the chart's filters as pills", () => {
  const base = { requirement: "required", seniorities: [], german: "any" };
  const render = (filters, extraOn = 0) => renderToStaticMarkup(
    <FilterPills filters={{ ...base, ...filters }} set={() => {}} toggleSeniority={() => {}} requiredLabel="Required only" extraOn={extraOn}>
      <span id="extra" />
    </FilterPills>);

  it("shows Required only as on by default and off when nice-to-have is included", () => {
    expect(render({})).toContain('aria-pressed="true">Required only<');
    expect(render({ requirement: "all" })).toContain('aria-pressed="false">Required only<');
  });

  it("says which seniority levels are on, in the pill itself", () => {
    expect(seniorityLabel([])).toBe("Any seniority");
    expect(seniorityLabel(["mid", "senior"])).toBe("Mid + Senior");
    expect(render({ seniorities: ["senior"] })).toMatch(/class="fpill on"[^>]*>Senior</);
  });

  it("words each German choice so it reads without a label beside it", () => {
    expect(germanLabel("any")).toBe("Any German");
    expect(germanLabel("not_required")).toBe("German: not required");
    const html = render({ german: "required" });
    expect(html).toContain('<label class="fpill pick on">');
    expect(html.match(/<option/g)).toHaveLength(4);
  });

  it("keeps the less-used filters closed until asked for, and open while one is set", () => {
    expect(render({})).not.toContain('id="extra"');
    const on = render({}, 2);
    expect(on).toContain('id="extra"');
    expect(on).toContain("More filters · 2");
  });
});

describe("Connect Claude", () => {
  it("is in the header of every page and on top of a city's jobs, but not on a comparison's or the home page", () => {
    for (const path of ["/", "/berlin", "/compare/berlin+munich"]) expect(firstPaint(path)).toContain('class="pill connect"');
    expect(firstPaint("/berlin")).toMatch(/<section class="card jobs"[^>]*><aside class="mcp"/);
    expect(firstPaint("/compare/berlin+munich")).not.toContain('class="mcp"');
  });

  // HIR-339: the connection is live, so both are links to the connect page.
  it("leads from the pill and the strip to the connect page, with no 'not available' left", () => {
    const html = renderToStaticMarkup(<><ConnectPill /><ConnectStrip /></>);
    expect(html.match(/<a [^>]*href="\/connect"/g)).toHaveLength(2);
    expect(html).not.toMatch(/not available|soon/i);
  });

  it("opens the connect page in the app on a plain click, and leaves a new-tab click to the browser", () => {
    const onOpen = vi.fn();
    const click = (extra) => { const e = { preventDefault: vi.fn(), button: 0, ...extra }; ConnectPill({ onOpen }).props.onClick(e); return e; };
    expect(click().preventDefault).toHaveBeenCalled();
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(click({ metaKey: true }).preventDefault).not.toHaveBeenCalled();
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("has its own page at /connect, with Claude's one-click link to the live connection", () => {
    const html = firstPaint("/connect");
    expect(html).toContain('id="connect-title"');
    expect(html).toContain(`href="${CLAUDE_INSTALL_URL.replaceAll("&", "&amp;")}"`);
    expect(CLAUDE_INSTALL_URL).toBe("https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=Hiring%20Radar&connectorUrl=https%3A%2F%2Fhiringradar.app%2Fmcp");
    // ChatGPT, Gemini and Grok have no such link: the address to copy and three steps each,
    // in alphabetical order with Claude so no assistant comes first by choice (HIR-556).
    const names = [...html.matchAll(/<h2>([^<]+)<\/h2>/g)].map((m) => m[1]);
    expect(names).toEqual(["ChatGPT", "Claude", "Gemini", "Grok"]);
    expect(html.match(/<code>https:\/\/hiringradar\.app\/mcp<\/code>/g)).toHaveLength(3);
    expect(html.match(/<ol>/g)).toHaveLength(3);
    // Gemini adds a custom server through Developer Mode; there is no "Connected Apps" (HIR-556).
    expect(html).toContain("Developer Mode");
    expect(html).not.toContain("Connected Apps");
  });

  it("opens by naming MCP and the four assistants, and links each one's own instructions", () => {
    const html = firstPaint("/connect");
    expect(html).toContain("any assistant that supports MCP can use it, including ChatGPT, Claude, Gemini and Grok.");
    for (const url of Object.values(PROVIDER_DOCS)) expect(html).toContain(`href="${url}"`);
    expect(Object.keys(PROVIDER_DOCS)).toEqual(["ChatGPT", "Claude", "Gemini", "Grok"]);
  });

  // Chandler, 3 Dec: the name a visitor reads is always "Hiring Radar", never "hiring-radar".
  it("writes the name as Hiring Radar in everything a visitor reads", () => {
    for (const path of ["/", "/berlin", "/connect"]) {
      const text = firstPaint(path).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
      expect(text).not.toMatch(/hiring-radar(?!\.app)/i);
      expect(firstPaint(path)).not.toMatch(/aria-label="[^"]*hiring-radar/);
    }
    expect(readFileSync(new URL("../index.html", import.meta.url), "utf8")).toContain("<title>Hiring Radar</title>");
  });

  it("names no single assistant on the pill or the strip", () => {
    const html = renderToStaticMarkup(<><ConnectPill /><ConnectStrip /></>);
    expect(html).toContain(">Connect MCP</a>");
    expect(html).not.toContain("Claude");
  });

  it("keeps the pill in the header on a phone, where other link pills are hidden", () => {
    expect(css).toContain(".hdr-actions a.pill:not(.connect) { display: none; }");
  });
});

describe("a city page's layout", () => {
  // HIR-604 (docs/city-page-ux-spec.md §1): the chart sits above the jobs, full width, and
  // the jobs card is the list, 400px wide, beside the opened job's pane.
  it("puts the chart above the jobs for one city, and keeps a comparison in one column", () => {
    expect(firstPaint("/berlin")).toContain('<main class="main split">');
    expect(firstPaint("/compare/berlin+munich")).toContain('<main class="main">');
    expect(css).toContain(".main.split { display: grid; grid-template-columns: minmax(0, 1fr); align-items: start; }");
    expect(css).not.toMatch(/\.main\.split > \.lead \{ position: sticky/);
  });

  it("keeps the opened job in view beside the list on a wide screen, never taller than the window", () => {
    expect(css).toContain(".jobs-body { display: grid; grid-template-columns: 400px minmax(0, 1fr); align-items: start; }");
    expect(css).toMatch(/\.pane \{ position: sticky; top: 16px; max-height: calc\(100vh - 32px\); overflow-y: auto;/);
  });

  it("makes the list and the pane two screens on a phone", () => {
    const phone = css.slice(css.lastIndexOf("@media (max-width: 720px) {"));
    expect(phone).toContain(".jobs-body.has-open .pane { display: flex; }");
    expect(phone).toContain(".jobs-body.has-open .list { display: none; }");
    expect(phone).toContain(".jobs-body .pane { display: none;");
    // the way back to the list exists only where the pane replaced it
    expect(css).toMatch(/\.pane-back \{ display: none;/);
    expect(phone).toContain(".pane-back { display: inline-flex; }");
  });

  it("moves What's rising out of the column that stays in view, to under the jobs", () => {
    const html = firstPaint("/berlin");
    const [lead, side, jobs, below] = ['<div class="stack lead">', '<div class="stack side">', '<section class="card jobs"', '<div class="below">'].map((t) => html.indexOf(t));
    expect(lead).toBeGreaterThan(-1);
    expect(side).toBeGreaterThan(lead);
    expect(jobs).toBeGreaterThan(side);
    expect(below).toBeGreaterThan(jobs);
    // a comparison has no single market to follow, so no such card and no empty box for it
    expect(firstPaint("/compare/berlin+munich")).not.toContain('class="below"');
  });

  it("stacks in the old order on a narrow screen: chart, what's rising, related skills, jobs", () => {
    const narrow = css.slice(css.lastIndexOf("@media (max-width: 1099px) {\n"));
    for (const rule of [".main.split > .stack { display: contents; }", ".main.split > .lead > * { order: 3; }", ".main.split > .lead > :first-child { order: 1; }",
      ".main.split > .side > .below { order: 2; }", ".main.split > .side > :first-child { order: 4; }"]) expect(narrow).toContain(rule);
  });
});

// HIR-604 (spec §6): the match pill's four plum bands, stepped, one tint each.
describe("the match pill's four bands", () => {
  it("steps at 80, 60 and 45 percent", () => {
    expect(matchBand(0.8)).toBe("m80");
    expect(matchBand(1)).toBe("m80");
    expect(matchBand(0.79)).toBe("m60");
    expect(matchBand(0.6)).toBe("m60");
    expect(matchBand(0.59)).toBe("m45");
    expect(matchBand(0.45)).toBe("m45");
    expect(matchBand(0.44)).toBe("m0");
    expect(matchBand(0.01)).toBe("m0");
    expect(matchBand(null)).toBeNull();
  });

  it("is drawn in the spec's exact tints, white text on the two darker ones", () => {
    expect(css).toContain("--cp-plum: #5E3A66;");
    expect(css).toContain("--cp-plum-60: #8A6392;");
    expect(css).toContain("--cp-plum-45: #C4A8C8;");
    expect(css).toContain("--cp-plum-pale: #EDE3EF;");
    expect(css).toContain(".fit.m80 { background: var(--cp-plum); color: #fff; }");
    expect(css).toContain(".fit.m60 { background: var(--cp-plum-60); color: #fff; }");
    expect(css).toContain(".fit.m45 { background: var(--cp-plum-45); color: var(--cp-ink); }");
    expect(css).toContain(".fit.m0 { background: var(--cp-plum-pale); color: var(--cp-ink); }");
  });

  it("never fills with coral: the New pill and the German tag are peach with a coral line", () => {
    expect(css).toContain(".tag.german { background: var(--cp-peach); border-color: var(--cp-coral); }");
    expect(css).toMatch(/\.new-tag \{[^}]*background: var\(--cp-peach\)/);
    expect(css).not.toMatch(/background(-color)?:\s*var\(--cp-coral\)/);
  });
});
