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
import { HeroChart, Tagline, heroFacts, heroPlace, heroRoles } from "./HomeHero.jsx";
import { CLAUDE_INSTALL_URL, ConnectPill, PROVIDER_DOCS } from "./ConnectClaude.jsx";
import { ALL_GERMANY, PLACES, placeBySlug } from "./format.js";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const firstPaint = (pathname) => {
  vi.stubGlobal("window", { location: { pathname, search: "", hash: "" } });
  try { return renderToStaticMarkup(<App />); } finally { vi.unstubAllGlobals(); }
};

// Chart rows as /api/skills sends them: most asked for first.
const row = (id, count, by_city = {}) => ({ skill_id: id, display: id.toUpperCase(), count, by_city });
const ROWS = Array.from({ length: 20 }, (_, i) => row(`s${i + 1}`, 100 - i * 5));

// The colour list itself, and the rule that it is the only place a colour is written,
// are held in colours.test.js (HIR-736).
describe("the palette", () => {
  it("never fills with the warning colour, and draws a missing skill as a colour, not a pattern", () => {
    expect(css).not.toMatch(/background(-color)?:\s*var\(--warn\)/);
    expect(css).toMatch(/\.fill\.gap \{ background: var\(--data-gap\); \}/);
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

  // HIR-474 / HIR-1313: the headline aligns with Jobs, with "your" marked and a 1-line
  // freshness/coverage subheader beneath it; the numbers headline and eyebrow are gone.
  it("leads with the tagline, as the page's one h1, and none of the removed lines", () => {
    expect(renderToStaticMarkup(<Tagline />)).toBe("<h1>Find the right job based on <mark>your</mark> skills.</h1>");
    const html = firstPaint("/");
    expect(html).toContain("Find the right job based on <mark>your</mark> skills.");
    expect(html).toContain("Refreshed daily with AI, ML, and data roles across Europe and the US.");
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

  it("starts the pickers on the lead market, so Find jobs is one press away", () => {
    const html = firstPaint("/");
    expect(html).toMatch(/<button[^>]*class="qb-btn"[^>]*><span class="qb-steady"><span>Berlin</);
    expect(html).not.toMatch(/<span>Pick a city</); // only the hidden sizer carries it
  });

  // HIR-478: "Forward Deployed Engineer" made the role picker wider and pushed Find jobs
  // onto a second row. Each picker is now as wide as its longest choice, so the box keeps
  // one shape: the role picker is a plain <select> (as wide as its longest option on its
  // own), and the city button carries every place name, hidden, in the shown name's cell.
  it("sizes the home city button to the longest place name, whichever is chosen", () => {
    const html = firstPaint("/");
    const button = html.match(/<button[^>]*class="qb-btn"[^>]*>(.*?)<\/button>/s)[1];
    for (const name of [...PLACES.map((p) => p.name), ALL_GERMANY.name, "Pick a city"]) {
      expect(button).toContain(`<span class="qb-sizer" aria-hidden="true">${name}</span>`);
    }
    expect(css).toMatch(/\.qb-steady > span \{ grid-area: 1 \/ 1;/);
    expect(css).toMatch(/\.qb-steady > \.qb-sizer \{ visibility: hidden; \}/);
  });

  it("keeps the home search box on one row: no picker sized to its choice, nothing wraps", () => {
    expect(css).not.toContain("field-sizing");
    expect(css).toMatch(/\.qbar\.landing \.qb \{ flex-wrap: nowrap;/);
    expect(css).toMatch(/\.qb-picks \{[^}]*flex-wrap: nowrap;/);
    expect(css).toMatch(/\.qbar\.landing \.qb-go \{ flex: none;/);
    // on a phone the box fills the width, so the stacked pickers do too
    expect(css).toMatch(/\.qbar\.landing \{ align-self: stretch; \}/);
  });

  it("leaves the city page's picker as wide as the city it shows", () => {
    expect(firstPaint("/berlin")).not.toContain("qb-sizer");
  });

  // Chandler, 1 Dec / HIR-1313: the home page is the tagline, subheader, and search box
  // only, centred on a photo. Role / in labels with Find jobs beside them; no compare link,
  // no chart, no market grid.
  it("puts Find jobs beside the labelled pickers, with nothing else on the page", () => {
    const html = firstPaint("/");
    expect(html).toMatch(/<label class="qb-lbl" for="qb-family">Role<\/label><select id="qb-family"/);
    expect(html).toMatch(/<span class="qb-lbl">in<\/span><div class="picker"/);
    expect(html).toMatch(/<div class="qb">.*<button type="button" class="qb-go">Find jobs →<\/button><\/div>/s);
    expect(html).not.toContain("or compare with another city");
    expect(html).not.toContain("+ Compare with…");
    expect(html).not.toContain('class="hero-chart"');
    expect(html).not.toContain('class="market-row"');
    expect(html).not.toContain('class="mcp-wrap"');
  });

  // HIR-671: a city page's row holds the filters where "+ Compare with…" was; the cities to
  // compare are picked inside the Compare cities tab.
  it("puts the filters, and no compare picker or Find jobs, in a city page's row", () => {
    const html = firstPaint("/berlin");
    expect(html).not.toContain("Compare with");
    expect(html).not.toContain("Find jobs");
    expect(html).toMatch(/<div class="qfilters" role="group" aria-label="Filters">/);
    expect(html).toContain('aria-label="Seniority: Any level"');
    expect(html).toContain('aria-label="Language: Any language"');
    expect(html).toContain('aria-label="More filters: More"');
    expect(html).not.toContain("Advanced filters");
  });

  it("picks the compared cities at the top of the Compare cities tab, with the same filters above", () => {
    const html = firstPaint("/compare/berlin+munich");
    expect(html).toContain('<span class="qb-cities">Berlin + Munich</span>');
    expect(html).toMatch(/<div class="cmp-cities" role="group" aria-label="Comparison">.*Remove Munich from the comparison/s);
    expect(html).toContain('aria-label="Seniority: Any level"');
    expect(html).not.toContain('class="fpills"');
  });

  it("styles Find jobs plum with white text, and the hero as a shaded photo with a butter-highlighted mark", () => {
    expect(css).toMatch(/\.qb-go \{[^}]*height: 56px;/);
    expect(css).toMatch(/\.btn\.primary, [^{]*\.qb-go, [^{]*\{ border-color: var\(--action\); background: var\(--action\); color: var\(--text-inverse\); \}/);
    expect(css).toMatch(/\.qbar\.landing \.qb-btn \{ height: 56px;/);
    expect(css).toMatch(/\.hero \{[^}]*background: var\(--hero-bg\)/);
    expect(css).toMatch(/--hero-bg:[^;]*radial-gradient/);
    expect(css).toMatch(/\.hero h1 \{[^}]*color: var\(--on-photo\); text-shadow:/);
    expect(css).toMatch(/\.hero h1 mark \{[^}]*background: var\(--highlight\); color: var\(--on-highlight\)/);
  });
});

describe("the Required only switch beside the chart", () => {
  // HIR-671: the pill row left the chart for the query row; this one switch stays, because
  // it decides how the chart counts a skill, not which jobs show.
  it("is on by default on Skill demand", () => {
    expect(firstPaint("/berlin/market")).toMatch(/<div class="market-filters"><button type="button" class="fpill" aria-pressed="true">Required only<\/button><\/div>/);
  });
});

describe("Connect Claude", () => {
  // HIR-627: the header pill is the one way in; the plum banner over a city's jobs is gone.
  it("is in the header of every page, and no banner sits on top of any job list", () => {
    for (const path of ["/", "/berlin", "/compare/berlin+munich"]) {
      expect(firstPaint(path)).toContain('class="pill connect"');
      expect(firstPaint(path)).not.toContain("Connect your AI assistant");
    }
  });

  // HIR-339: the connection is live, so the pill is a link to the connect page.
  it("leads from the pill to the connect page, with no 'not available' left", () => {
    const html = renderToStaticMarkup(<ConnectPill />);
    expect(html.match(/<a [^>]*href="\/connect"/g)).toHaveLength(1);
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

  // HIR-1282: ChatGPT's Add custom MCP server dialog defaults Authentication to OAuth (with no
  // obvious dropdown arrow), requires ticking the risk notice, and submits as "Create as a plugin".
  it("guides ChatGPT users past the OAuth default and through creating and installing the plugin", () => {
    const html = firstPaint("/connect");
    expect(html).toContain("Server URL");
    expect(html).toContain("defaults to OAuth");
    expect(html).toContain("No authentication");
    expect(html).toContain("I understand and want to continue");
    expect(html).toContain("Create as a plugin");
    expect(html).toContain("Couldn&#x27;t discover OAuth settings");
    expect(PROVIDER_DOCS.ChatGPT).toBe("https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt");
  });

  // Chandler, 3 Dec: the name a visitor reads is always "Hiring Radar", never "hiring-radar".
  it("writes the name as Hiring Radar in everything a visitor reads", () => {
    for (const path of ["/", "/berlin", "/berlin/market", "/berlin/jobs/1", "/jobs/1", "/compare/berlin+munich", "/connect"]) {
      const text = firstPaint(path).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
      expect(text).not.toMatch(/hiring-radar(?!\.app)/i);
      expect(firstPaint(path)).not.toMatch(/aria-label="[^"]*hiring-radar/);
    }
    expect(readFileSync(new URL("../index.html", import.meta.url), "utf8")).toContain("<title>Hiring Radar</title>");
  });

  // HIR-584: text that only shows once data arrives is not in the first paint above, so the
  // source is checked too. The lowercase name may appear only as an identifier: a storage
  // key ("hiring-radar.saved.v1", "hiring-radar:flagger"), the repo's address, or the tag
  // on a console message.
  it("uses the lowercase name in the site's source only as an identifier", () => {
    const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
    const files = Object.entries(import.meta.glob(["./*.{js,jsx}", "!./*.test.{js,jsx}"], { query: "?raw", import: "default", eager: true }));
    expect(files.length).toBeGreaterThan(10);
    const named = [];
    for (const [file, src] of [["index.html", html], ...files]) {
      const left = src.replace(/"hiring-radar[.:][\w.:-]+"/g, "")
        .replace(/github\.com\/chandlershortlidge\/hiring-radar\//g, "")
        .replace(/`\[hiring-radar\] /g, "");
      if (/hiring-radar/i.test(left)) named.push(file);
    }
    expect(named).toEqual([]);
  });

  it("names no single assistant on the pill", () => {
    const html = renderToStaticMarkup(<ConnectPill />);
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
  // HIR-605: the chart has a tab of its own; Jobs is the strip and the list.
  it("puts the chart on Market and Compare, and the job list on Jobs and Compare", () => {
    const [jobs, market, compare] = ["/berlin", "/berlin/market", "/compare/berlin+munich"].map(firstPaint);
    expect([jobs, market, compare].map((h) => h.includes('class="card chart"'))).toEqual([false, true, true]);
    expect([jobs, market, compare].map((h) => h.includes('class="card jobs"'))).toEqual([true, false, true]);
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

  // HIR-644: on Jobs the list is joined to the tabs row, one hairline between them and no
  // page showing through; Skill demand and Compare open with other things and keep the gap.
  it("joins the job list to the tabs row on the Jobs tab only", () => {
    const [jobs, market, compare] = ["/berlin", "/berlin/market", "/compare/berlin+munich"].map(firstPaint);
    expect(jobs).toContain('<main class="main joined">');
    expect(market).not.toContain(" joined");
    expect(compare).not.toContain(" joined");
    expect(css).toContain(".main.joined { padding-top: 0; }");
    expect(css).toContain(".main.joined > .card.jobs { border-top: 0; border-radius: 0 0 8px 8px; }");
    // nothing on a phone puts the gap or the top line back
    const phone = css.slice(css.lastIndexOf("@media (max-width: 720px) {"));
    expect(phone).not.toMatch(/\.main[^{]*\{[^}]*padding-top/);
  });

  it("puts What's rising under the jobs, and only on the Jobs tab", () => {
    const html = firstPaint("/berlin");
    expect(html.indexOf('<div class="below">')).toBeGreaterThan(html.indexOf('<section class="card jobs"'));
    expect(firstPaint("/berlin/market")).not.toContain('class="below"');
    expect(firstPaint("/compare/berlin+munich")).not.toContain('class="below"');
  });

  it("keeps the panels beside the Market chart in view, and stacks them on a narrow screen", () => {
    expect(css).toMatch(/\.market-side \{ position: sticky;/);
    expect(css).toContain(".market-side { position: static; max-height: none; }");
  });

  // HIR-736: bars are data, near-black, and a skill not in the profile light grey;
  // plum is kept for things you can click.
  it("draws Market's bars in near-black, and a missing skill in light grey", () => {
    expect(css).toContain(".main.market .fill { background: var(--data); }");
    expect(css).toContain(".main.market .fill.gap { background: var(--data-gap); }");
  });
});

// HIR-738 (spec §2): the match pill is a tiny ring filled in near-black, the opened job's
// ring in miniature, with near-black words beside it; "Low match" in quiet grey. No fill
// and no plum: plum is for things you can click, and the pill can't be clicked.
describe("the match pill", () => {
  const rule = (sel) => css.match(new RegExp(`(?:^|\\n)${sel.replace(/[.*]/g, "\\$&")} \\{([^}]*)\\}`))?.[1] ?? "";
  it("has no fill and no plum, near-black words, quiet grey when low", () => {
    expect(rule(".fit")).toContain("color: var(--text);");
    expect(rule(".fit")).not.toMatch(/background|--action|--selected/);
    expect(rule(".fit.low")).toContain("color: var(--text-quiet);");
    expect(css).not.toMatch(/\.fit\.m(80|60|45|0)\b/);
    expect(css).not.toContain("--match-60");
  });

  it("draws its ring like the job's: a light track and a near-black arc", () => {
    expect(rule(".fit .mini-ring .track")).toContain("stroke: var(--line);");
    expect(rule(".fit .mini-ring .arc")).toContain("stroke: var(--data);");
  });

  // The row's "German required" tag went with HIR-694 (rows carry no tags); the coral line
  // lives on in the opened job's German-required fact box.
  it("never fills with coral: the New pill is butter (HIR-736)", () => {
    expect(css).toMatch(/\.new-tag \{[^}]*background: var\(--highlight\)/);
    expect(css).not.toMatch(/background(-color)?:\s*var\(--warn\)/);
  });
});
