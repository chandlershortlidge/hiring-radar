// CV text → taxonomy skill ids, to pre-select the profile's chips. Runs in the browser and
// nowhere else: the CV never reaches the server or a provider (DECISIONS 2026-11-01, HIR-14).
//
// Does: find every taxonomy skill whose display name or one of its aliases appears in the
// CV text as a whole word, and report which phrase matched so the UI can show its work.
//
// Does NOT: call a model, rank, score, infer a seniority or anything else about the person,
// read files (that's cvText.js), or decide what a skill is — the taxonomy does that. The
// result is a suggestion the person edits before saving; it is never saved on its own.
//
// Invariants:
//   - Matching is literal. A paraphrase the taxonomy has no alias for is missed, by design:
//     a miss costs one click, a false positive quietly corrupts every job match afterwards.
//   - A phrase matches only at word boundaries, so "Go" does not match "going" and "RAG"
//     does not match "ragged". A boundary is required on each side where the phrase's own
//     edge character is a letter or digit — so "C++" still matches in "C++11".
//   - Case-insensitive, except the phrases in CASE_SENSITIVE: "ReAct" (the agent pattern)
//     and "React" (the framework) differ only by case, exactly as app/taxonomy.py has it.
//   - Phrases shorter than MIN_PHRASE characters are never matched. "R", "C#" and "Go" as
//     bare tokens are far more often prose, an initial or "go-live" than a skill claim.
//     "Go" is still reachable through its "golang" alias; R and C# stay hand-ticked.
//   - Whitespace is collapsed before matching, the same way app/extract.py's _norm does it,
//     so a PDF that wraps "Machine Learning" across two lines still matches. Without this a
//     wrapped multi-word skill is missed, and PDFs wrap constantly.
//   - Hyphens and slashes count as whitespace, on the CV text and on the skill phrase alike
//     (HIR-100), so "Prompt-Engineering" matches `prompt engineering`, "Machine-Learning-
//     Konzepten" matches `machine learning` and "SQLite/Postgres" matches either side.
//     German postings and CVs hyphenate constantly. Dots are NOT separators: ".NET" and
//     "Node.js" have to stay one token. This only ever adds matches — a hyphen was already
//     a word boundary, so nothing that matched before stops matching.
//   - Pure and deterministic: same text in, same ids out, sorted by id.
//   - Bare "spring" is also the season (HIR-1025). For the phrases in SEASON_WORDS, a CV
//     counts the word only when it starts with a capital and is not next to a season word:
//     "Java, Spring, Docker" ticks Spring Boot, "from spring" and "Spring 2027" do not.
//     "Spring Boot" matches through its own phrase. A Spring product name right after the
//     word ("Spring Framework", "in Spring MVC", "from Spring Cloud") always counts, season
//     word before it or not (HIR-1064). A year after it, even past a comma, a bracket or a
//     curly apostrophe ("Spring ’27", "Spring, 2024", "Spring (2024)"), makes it the season;
//     a range of years ("Java, Spring, 2019 - 2022") or another number ("Spring, 1000+
//     users") does not (HIR-1165). "Data" and "Security" are products only when no job word
//     follows them: "in Spring" then "Data Analyst" is the season (HIR-1165).
//     CV reading only: the skill list and the reading of job postings are unchanged.
//
// Four CV-only rules sit on top of the literal match (HIR-661, from the persona CVs). Each
// fills a skill only when the skill list has it, and none of them touches the skill list
// itself, so the model's reading of postings is unchanged:
//   - CV_PHRASES: spellings a CV uses that the skill list has no alias for ("sklearn",
//     "k8s", "system design").
//   - A bare "Go", capitalised, counts when it stands alone as an item of a list
//     ("Python, Go, SQL"); "Go-live", "go to market" and "Let's Go!" still do not.
//   - IMPLIES: a skill the CV's words imply ("regression", "classification", scikit-learn
//     → Machine Learning). "Regression testing" implies nothing, and neither does
//     "Regression" in a list of kinds of test ("Testing: Functional, Regression, Smoke",
//     HIR-1165): a testing word within 40 characters either side cancels it.
//   - NOT_FOR: phrases that contain a skill's alias but mean something else. "A/B testing"
//     is not Software Testing.

export const MIN_PHRASE = 3;
export const CASE_SENSITIVE = new Set(["ReAct", "React"]);

const ALNUM = /[\p{L}\p{N}]/u;

function alnum(ch) {
  return ch !== undefined && ALNUM.test(ch);
}

// One space between words, no leading or trailing space. Mirrors app/extract.py's _norm.
export function collapse(s) {
  return (s || "").replace(/\s+/g, " ").trim();
}

// The characters that read as a word break inside a compound: hyphen and slash. Not the dot
// (".NET", "Node.js") and not the plus ("C++").
const SEPARATORS = /[-/]+/g;

// Collapse, with hyphens and slashes turned into spaces first. Applied to both sides of a
// comparison, so a spaced phrase and a hyphenated one meet in the middle.
export function flatten(s) {
  return collapse((s || "").replace(SEPARATORS, " "));
}

// A phrase occurs in `text` as a whole word. `text` and `phrase` must already agree on case.
export function occursAsWord(text, phrase) {
  if (!phrase) return false;
  const needLeft = alnum(phrase[0]);
  const needRight = alnum(phrase[phrase.length - 1]);
  let from = 0;
  for (;;) {
    const at = text.indexOf(phrase, from);
    if (at === -1) return false;
    const leftOk = !needLeft || !alnum(text[at - 1]);
    const rightOk = !needRight || !alnum(text[at + phrase.length]);
    if (leftOk && rightOk) return true;
    from = at + 1;
  }
}

// Bare words a CV also uses for a season, and the neighbours that make them a season.
// A neighbour is the word right before or right after, with only spaces between (after
// hyphens and slashes became spaces, so "Spring/Summer 2027" reads as a season).
const SEASON_BEFORE = new Set([
  "in", "from", "by", "since", "until", "till", "this", "next", "last", "early", "late",
  "mid", "during", "starting", "summer", "autumn", "fall", "winter",
]);
const SEASON_AFTER = /^(?:['’‘]?\d{2}|\d{4}|semester|term|break|season|intake|of|summer|autumn|fall|winter)$/u;
// A year right after the word, past a comma, colon or bracket: "Spring, 2024", "Spring (2024)".
// A year, not any number: "Spring, 1000+ users" is the framework (HIR-1165).
const YEAR_AFTER = /^\s*[,:(]?\s*(?:['’‘]\d{2}|(?:19|20)\d{2})(?![\p{L}\p{N}+])/u;
// A range of years right after the word is the dates of a job that used it: "Java/Spring
// (2019–2022)", "Java, Spring, 2019 - 2022" (hyphens are spaces by then), "2019 – present".
const RANGE_AFTER = /^\s*[,:(]?\s*(?:19|20)\d{2}\s*[–—]?\s*(?:(?:19|20)\d{2}|present|now|today|heute)(?![\p{L}\p{N}])/iu;
// Product names that make the word the framework whatever comes before it (HIR-1064).
const PRODUCT_AFTER = new Set(["framework", "mvc", "cloud", "boot", "data", "security", "webflux"]);
// "Data" and "Security" also start a job title or a field: "Exchange in Spring" then "Data
// Analyst" on the next line, "Winter/Spring Data Science Fellowship" (HIR-1165). With one of
// these words after them they are not the product, and the season words decide.
const NOT_PRODUCT_AFTER = new Set(["analyst", "analysts", "analysis", "analytics", "science", "scientist",
  "scientists", "engineer", "engineers", "engineering", "specialist", "consultant", "manager", "officer",
  "intern", "internship", "fellow", "fellowship", "architect", "lead", "team", "protection", "researcher"]);
export const SEASON_WORDS = new Set(["spring"]);

// `word` occurs in `text` (flattened, original case) capitalised, and not as a season.
export function occursAsNamedTool(text, word) {
  const re = new RegExp(`(?<![\\p{L}\\p{N}])${word}(?![\\p{L}\\p{N}])`, "giu");
  for (const m of text.matchAll(re)) {
    if (m[0][0] === m[0][0].toLowerCase()) continue; // "spring", not "Spring"
    const before = /([\p{L}\p{N}']+) $/u.exec(text.slice(0, m.index));
    const rest = text.slice(m.index + m[0].length);
    const after = /^ ([\p{L}\p{N}'’‘]+)(?: ([\p{L}\p{N}]+))?/u.exec(rest);
    const product = after && PRODUCT_AFTER.has(after[1].toLowerCase())
      && !NOT_PRODUCT_AFTER.has((after[2] || "").toLowerCase());
    if (product) return true;
    if (before && SEASON_BEFORE.has(before[1].toLowerCase())) continue;
    if (RANGE_AFTER.test(rest)) return true;
    if (after && SEASON_AFTER.test(after[1].toLowerCase())) continue;
    if (YEAR_AFTER.test(rest)) continue;
    return true;
  }
  return false;
}

// The phrases that stand for a skill: its display name first, then its aliases.
export function phrasesFor(skill) {
  const all = [skill.display, ...(skill.aliases || [])];
  return all
    .filter((p) => typeof p === "string")
    .map(collapse)
    .filter((p) => p.length >= MIN_PHRASE);
}

// Spellings a CV uses for a skill that the skill list has no alias for. CV reading only.
export const CV_PHRASES = {
  "scikit-learn": ["sklearn"],
  kubernetes: ["k8s"],
  "software-architecture": ["system design", "systems design"],
};

// "Go" as one item of a list: a list mark or the start of a line before it, a list mark or
// the end of a line after it. Case-sensitive, on the CV's own text (before hyphens become
// spaces), so "Go-live" and "go to market" never match.
const GO_IN_A_LIST = /(?:^|[,;|•·:(])[ \t]*Go[ \t]*(?=$|[,;|•·)])/mu;

// A skill implied by another the CV names, or by words that only describe that skill's work.
// Matched on the flattened, lower-case text. A word with `notNear` counts only where that
// pattern is not within NEAR characters of it.
const NEAR = 40;
const said = (w, lower) => [...lower.matchAll(new RegExp(w.re.source, "gu"))].some((m) => !w.notNear
  || !w.notNear.test(lower.slice(Math.max(0, m.index - NEAR), m.index + m[0].length + NEAR)));
export const IMPLIES = {
  "machine-learning": {
    skills: ["scikit-learn"],
    words: [
      { say: "regression", re: /(?<![\p{L}\p{N}])regression(?![\p{L}\p{N}])(?! tests?(?![\p{L}]))(?! testing)(?! suites?(?![\p{L}]))/u,
        notNear: /(?<![\p{L}\p{N}])(?:tests?|testing|testers?|qa|smoke|sanity|selenium|cypress|e2e)(?![\p{L}\p{N}])/u },
      { say: "classification", re: /(?<![\p{L}\p{N}])classification(?![\p{L}\p{N}])/u },
    ],
  },
};

// Phrases that contain one of a skill's aliases but name a different thing, masked out
// before that skill is matched. Matched on the flattened, lower-case text.
const NOT_FOR = {
  testing: /(?<![\p{L}\p{N}])(?:a b|split|hypothesis|significance|statistical|usability|user) test(?:s|ing)?(?![\p{L}\p{N}])/gu,
};

/**
 * Match a CV's text against the taxonomy.
 *
 * `skills` is the taxonomy as the browser already holds it: [{ id, display, aliases }].
 * Returns { ids, found }, where `found` carries the phrase that matched each skill so the
 * drawer can tell the person why a chip is ticked. Sorted by id.
 */
export function matchCvSkills(cvText, skills) {
  const text = flatten(typeof cvText === "string" ? cvText : "");
  const lower = text.toLowerCase();
  const found = [];

  for (const skill of skills || []) {
    if (!skill || !skill.id) continue;
    const masked = NOT_FOR[skill.id] ? lower.replace(NOT_FOR[skill.id], " ") : lower;
    for (const phrase of phrasesFor(skill)) {
      const exact = CASE_SENSITIVE.has(phrase);
      const needle = flatten(phrase);
      const hit = SEASON_WORDS.has(needle.toLowerCase())
        ? occursAsNamedTool(text, needle.toLowerCase())
        : exact
          ? occursAsWord(text, needle)
          : occursAsWord(masked, needle.toLowerCase());
      if (hit) {
        found.push({ id: skill.id, display: skill.display, phrase });
        break; // one reason is enough; the display name is tried first
      }
    }
  }

  const known = new Map((skills || []).filter((x) => x && x.id).map((x) => [x.id, x]));
  const has = (id) => found.some((f) => f.id === id);
  const add = (id, phrase) => {
    if (known.has(id) && !has(id)) found.push({ id, display: known.get(id).display, phrase });
  };
  for (const [id, phrases] of Object.entries(CV_PHRASES)) {
    const hit = phrases.find((p) => occursAsWord(lower, flatten(p).toLowerCase()));
    if (hit) add(id, hit);
  }
  if (GO_IN_A_LIST.test(typeof cvText === "string" ? cvText : "")) add("go", "Go");
  for (const [id, rule] of Object.entries(IMPLIES)) {
    const by = rule.skills.find(has);
    if (by) { add(id, known.get(by)?.display || by); continue; }
    const word = rule.words.find((w) => said(w, lower)); // lower-case, as the patterns are (HIR-1064)
    if (word) add(id, word.say);
  }

  found.sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  return { ids: found.map((f) => f.id), found };
}
