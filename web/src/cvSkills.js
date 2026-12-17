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
//
// Four CV-only rules sit on top of the literal match (HIR-661, from the persona CVs). Each
// fills a skill only when the skill list has it, and none of them touches the skill list
// itself, so the model's reading of postings is unchanged:
//   - CV_PHRASES: spellings a CV uses that the skill list has no alias for ("sklearn",
//     "k8s", "system design").
//   - A bare "Go", capitalised, counts when it stands alone as an item of a list
//     ("Python, Go, SQL"); "Go-live", "go to market" and "Let's Go!" still do not.
//   - IMPLIES: a skill the CV's words imply ("regression", "classification", scikit-learn
//     → Machine Learning). "Regression testing" implies nothing.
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
// Matched on the flattened, lower-case text.
export const IMPLIES = {
  "machine-learning": {
    skills: ["scikit-learn"],
    words: [
      { say: "regression", re: /(?<![\p{L}\p{N}])regression(?![\p{L}\p{N}])(?! tests?(?![\p{L}]))(?! testing)(?! suites?(?![\p{L}]))/u },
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
      const hit = exact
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
    const word = rule.words.find((w) => w.re.test(text));
    if (word) add(id, word.say);
  }

  found.sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  return { ids: found.map((f) => f.id), found };
}
