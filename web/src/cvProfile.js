// CV text → the languages it lists and the highest finished degree with its field, to
// pre-fill the profile next to the skills cvSkills.js finds (HIR-670, spec §7a items 2, 7, 8).
// Runs in the browser and nowhere else, like cvSkills.js: no model, no upload, nothing kept.
//
// Does: find language names the CV lists, as one canonical English name each ("Deutsch" →
// "German"); find the highest degree (PhD > Master's > Bachelor's, a bootcamp below them)
// and the field written after it; see whether the CV says the person's work ran in
// production (HIR-1024); write the drawer's one-line summary; merge all of it into a
// profile.
//
// Does NOT: keep a level next to a language (names only; a beginner level or "No German"
// leaves the language out, HIR-790), guess a field it cannot see,
// read a role from anywhere but the CV's header, read seniority, answer "no" to production
// experience, or call a model.
//
// Invariants:
//   - A miss costs the visitor one click; a false language or degree quietly changes which
//     jobs read as "German required" or "degree required" for them. So both readers only
//     fill what the CV states in a form that cannot be prose:
//       * a language counts when it sits under a languages heading ("Languages",
//         "Sprachkenntnisse", ...) or has a level right next to it ("German (B1)",
//         "fluent in French", "Muttersprache: Deutsch"). "Worked for a German bank" and
//         "Nationality: Irish" add nothing.
//       * a degree counts when it is finished: one with "present", "expected", "candidate"
//         and the like right after it is in progress and does not count.
//   - Language names match with their capital (or in capitals): "polish the UI" is not
//     Polish, and "programming languages" is not a languages heading.
//   - The text may come as one long line (pdf.js joins a page's text with spaces), so no
//     rule depends on line breaks; a line break only ever ends a field or a section sooner.
//   - Pure and deterministic. Languages come back in the order the CV first names them.

import { DEGREE_NAMES } from "./format.js";

// --- languages ---------------------------------------------------------------------------

// Canonical English name → the other spellings a CV uses: German, and the language's own
// name where it is written in Latin letters. 47 languages.
export const LANGUAGES = {
  English: ["Englisch", "Inglés", "Anglais", "Inglese"],
  German: ["Deutsch", "Alemán", "Allemand", "Tedesco"],
  French: ["Französisch", "Français", "Francais", "Francés"],
  Spanish: ["Spanisch", "Español", "Espanol", "Castellano"],
  Italian: ["Italienisch", "Italiano"],
  Portuguese: ["Portugiesisch", "Português", "Portugues"],
  Dutch: ["Niederländisch", "Holländisch", "Nederlands"],
  Polish: ["Polnisch", "Polski"],
  Russian: ["Russisch"],
  Ukrainian: ["Ukrainisch"],
  Turkish: ["Türkisch", "Türkçe"],
  Arabic: ["Arabisch"],
  Chinese: ["Chinesisch", "Mandarin"],
  Cantonese: ["Kantonesisch"],
  Japanese: ["Japanisch"],
  Korean: ["Koreanisch"],
  Hindi: [],
  Bengali: ["Bengalisch", "Bangla"],
  Urdu: [],
  Punjabi: [],
  Tamil: [],
  Persian: ["Persisch", "Farsi"],
  Hebrew: ["Hebräisch"],
  Greek: ["Griechisch"],
  Swedish: ["Schwedisch", "Svenska"],
  Danish: ["Dänisch", "Dansk"],
  Norwegian: ["Norwegisch", "Norsk"],
  Finnish: ["Finnisch", "Suomi"],
  Icelandic: ["Isländisch"],
  Czech: ["Tschechisch", "Čeština"],
  Slovak: ["Slowakisch"],
  Hungarian: ["Ungarisch", "Magyar"],
  Romanian: ["Rumänisch", "Română"],
  Bulgarian: ["Bulgarisch"],
  Croatian: ["Kroatisch", "Hrvatski"],
  Serbian: ["Serbisch", "Srpski"],
  Slovenian: ["Slowenisch", "Slovene"],
  Albanian: ["Albanisch"],
  Lithuanian: ["Litauisch"],
  Latvian: ["Lettisch"],
  Estonian: ["Estnisch"],
  Catalan: ["Katalanisch", "Català"],
  Irish: ["Irisch"],
  Latin: ["Latein"],
  Vietnamese: ["Vietnamesisch"],
  Thai: ["Thailändisch"],
  Indonesian: ["Indonesisch"],
  Malay: ["Malaiisch"],
  Tagalog: ["Filipino"],
  Swahili: ["Suaheli", "Kiswahili"],
};

const L = "[\\p{L}\\p{N}]";
const word = (alts) => `(?<!${L})(?:${alts})(?!${L})`;
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// Every spelling, as written and in capitals, → its canonical name.
const SPELLING = new Map();
for (const [name, others] of Object.entries(LANGUAGES)) {
  for (const s of [name, ...others]) { SPELLING.set(s, name); SPELLING.set(s.toUpperCase(), name); }
}
// Longest first, so the alternation never stops at a shorter spelling's prefix.
const LANG_RE = new RegExp(word([...SPELLING.keys()].sort((a, b) => b.length - a.length).map(esc).join("|")), "gu");

// A languages heading. Not one with "Programming", "Coding" or "Computer" in front of it.
const HEADINGS = ["Languages", "Language skills", "Language Skills", "Spoken languages", "Spoken Languages",
  "Sprachen", "Sprachkenntnisse", "Fremdsprachen", "Fremdsprachenkenntnisse",
  "LANGUAGES", "LANGUAGE SKILLS", "SPRACHEN", "SPRACHKENNTNISSE", "FREMDSPRACHEN"];
const HEADING_RE = new RegExp(
  `(?<!(?:Programming|programming|PROGRAMMING|Coding|coding|CODING|Computer|computer|COMPUTER)\\s{0,3})` +
  word(HEADINGS.sort((a, b) => b.length - a.length).map(esc).join("|")), "gu");

// Words that start the next section of a CV: a languages section ends at one of them.
const SECTION_WORDS = new Set(["experience", "work", "employment", "education", "skills", "projects", "project",
  "interests", "hobbies", "certifications", "certificates", "publications", "summary", "profile", "about",
  "contact", "references", "awards", "volunteering", "volunteer", "courses", "training", "tools", "technical",
  "berufserfahrung", "erfahrung", "ausbildung", "bildung", "kenntnisse", "projekte", "interessen", "hobbys",
  "zertifikate", "werdegang", "kontakt", "weiterbildung", "studium", "praktika", "engagement"]);

// Level words that, right next to a language name, mean the CV is stating it speaks it.
// STRICT ones count even with only a space between ("German native", "fluent German").
const STRICT_LEVEL = new Set(["native", "fluent", "fluently", "bilingual", "muttersprache", "muttersprachlich",
  "muttersprachler", "muttersprachlerin", "fließend", "verhandlungssicher", "grundkenntnisse", "mother"]);
// The rest count inside brackets or after a colon or dash ("German (working proficiency)",
// "English – professional"), and inside a languages section.
const LEVEL = new Set([...STRICT_LEVEL, "tongue", "proficient", "proficiency", "professional", "business",
  "conversational", "intermediate", "advanced", "upper", "lower", "basic", "basics", "beginner", "elementary",
  "working", "limited", "full", "good", "very", "excellent", "first", "second", "language", "level", "niveau",
  "written", "spoken", "and", "or", "und", "oder", "in", "a", "the", "with", "speaker", "gut", "sehr", "kenntnisse",
  "fortgeschritten", "anfänger", "konversationssicher", "cefr", "ger", "toefl", "ielts", "telc", "testdaf",
  "goethe", "delf", "dele", "certificate", "zertifikat", "nativ", "c1", "c2", "b1", "b2", "a1", "a2"]);

const isCefr = (w) => /^[abc][12]$/i.test(w);
const isLevel = (w) => LEVEL.has(w.toLowerCase()) || isCefr(w) || /^\d+([.,]\d+)?$/.test(w);
const isStrict = (w) => STRICT_LEVEL.has(w.toLowerCase()) || isCefr(w);
// Inside a bracket or after a colon, a level word itself, not a connector or a number:
// "German (in Berlin)" and "Spanish (2019)" say nothing about speaking it.
const CONNECTIVES = new Set(["and", "or", "und", "oder", "in", "a", "the", "with"]);
const isLevelWord = (w) => !CONNECTIVES.has(w.toLowerCase()) && (LEVEL.has(w.toLowerCase()) || isCefr(w));

const WORD_RE = /[\p{L}\p{N}]+/gu;
const words = (s) => s.match(WORD_RE) || [];

// The stretch of text a languages heading governs: up to the next section word, a blank
// line, four words in a row that are neither a language nor a level, or 300 characters.
function sectionSpans(text) {
  const spans = [];
  for (const h of text.matchAll(HEADING_RE)) {
    const start = h.index + h[0].length;
    let end = Math.min(text.length, start + 300);
    const blank = /\n\s*\n/.exec(text.slice(start, end));
    if (blank) end = start + blank.index;
    let unknown = 0;
    for (const w of text.slice(start, end).matchAll(WORD_RE)) {
      const t = w[0];
      if (SPELLING.has(t)) { unknown = 0; continue; }
      if (SECTION_WORDS.has(t.toLowerCase()) && /^\p{Lu}/u.test(t)) { end = start + w.index; break; }
      if (isLevel(t)) continue;
      if (++unknown >= 4) { end = start + w.index; break; }
    }
    spans.push([start, end]);
  }
  return spans;
}

// Does the CV state a level right next to this mention of a language?
function hasLevelNextTo(text, at, len) {
  const after = text.slice(at + len, at + len + 60);
  const paren = /^\s*\(([^()]{0,40})\)/.exec(after);
  if (paren && words(paren[1]).some(isLevelWord)) return true;
  const sep = /^\s*[:–—-]\s*([\p{L}\p{N}]+)/u.exec(after);
  if (sep && isLevelWord(sep[1])) return true;
  const next = /^\s+([\p{L}\p{N}]+)/u.exec(after);
  if (next && isStrict(next[1])) return true;
  const before = words(text.slice(Math.max(0, at - 40), at)).slice(-2);
  const [b2, b1] = [before[before.length - 2] || "", before[before.length - 1] || ""];
  if (/^(native|fluent|bilingual|muttersprache)$/i.test(b1)) return true;
  if (/^(in)$/i.test(b1) && /^(fluent|proficient|fließend)$/i.test(b2)) return true;
  return false;
}

// A mention that says the person does not speak the language, or speaks only a beginner's
// amount (HIR-790): "No German", "German: none", "German (A2)", "basic German",
// "Französisch – Grundkenntnisse". Such a mention never adds the language, because a
// listed language counts as spoken and German on the profile shows the German-required
// jobs. Read only right next to the name: after it in a bracket, after a colon or dash, or
// as the next word; before it as the word just before (spaces only between), optionally
// with "knowledge of" / "Kenntnisse in" in between.
const NOT_SPOKEN = new Set(["no", "none", "not", "nil", "without", "kein", "keine", "keinerlei", "ohne", "nein"]);
const BEGINNER = new Set(["a1", "a2", "basic", "basics", "beginner", "beginners", "elementary", "learning",
  "grundkenntnisse", "grundlagen", "anfänger", "anfängerin", "anfängerkenntnisse"]);
const shallow = (w) => NOT_SPOKEN.has(w.toLowerCase()) || BEGINNER.has(w.toLowerCase());
const SHALLOW_BEFORE = new RegExp(`(?<!${L})(?:${[...NOT_SPOKEN, ...BEGINNER].map(esc).join("|")})` +
  "\\s+(?:(?:knowledge|kenntnisse|skills)\\s+(?:of|in)\\s+)?$", "iu");

function notReallySpoken(text, at, len) {
  const after = text.slice(at + len, at + len + 60);
  const paren = /^\s*\(([^()]{0,40})\)/.exec(after);
  if (paren && words(paren[1]).some(shallow)) return true;
  const sep = /^\s*[:–—-]\s*([\p{L}\p{N}]+)/u.exec(after);
  if (sep && shallow(sep[1])) return true;
  // The next word, unless a language follows it: in "Hindi Basic German" (a one-line pdf),
  // "Basic" is German's level, not Hindi's.
  const next = /^[ \t]+([\p{L}\p{N}]+)(?:[ \t]+([\p{L}\p{N}]+))?/u.exec(after);
  if (next && shallow(next[1]) && !/^(no|not)$/i.test(next[1]) && !SPELLING.has(next[2] || "")) return true;
  return SHALLOW_BEFORE.test(text.slice(Math.max(0, at - 40), at));
}

// Every spelling in lower case → its canonical name: a typed entry is read in any case.
const ANY_CASE = new Map([...SPELLING].map(([s, name]) => [s.toLowerCase(), name]));

/**
 * The languages one entry the visitor typed under "+ Add a language" names, canonical
 * English names: "Deutsch (Muttersprache)" → ["German"]. A name the words around it undercut
 * — "No German", "German (A2)", "learning German" — is left out by the same rule the CV
 * reader uses, so typing a CV's words gives the CV's answer (HIR-960).
 */
export function typedLanguages(entry) {
  const text = typeof entry === "string" ? entry : "";
  const out = [];
  for (const m of text.matchAll(/[\p{L}\p{N}]+/gu)) {
    const name = ANY_CASE.get(m[0].toLowerCase());
    if (!name || out.includes(name)) continue;
    if (!notReallySpoken(text, m.index, m[0].length)) out.push(name);
  }
  return out;
}

/**
 * The languages a CV lists, canonical English names, in the order it first names them. A
 * language whose every mention says "not spoken" or a beginner's level is left out.
 */
export function findLanguages(cvText) {
  const text = typeof cvText === "string" ? cvText : "";
  const spans = sectionSpans(text);
  const inSection = (i) => spans.some(([s, e]) => i >= s && i < e);
  const out = [];
  for (const m of text.matchAll(LANG_RE)) {
    const name = SPELLING.get(m[0]);
    if (out.includes(name)) continue;
    if (notReallySpoken(text, m.index, m[0].length)) continue;
    if (inSection(m.index) || hasLevelNextTo(text, m.index, m[0].length)) out.push(name);
  }
  return out;
}

// --- degree ------------------------------------------------------------------------------

export const DEGREE_ORDER = ["bootcamp", "bachelor", "master", "phd"];

// How a CV writes each degree. `named` marks the word forms ("Bachelor of ...") after
// which "of Science"/"of Arts" names the kind of degree, not its field.
const DEGREES = [
  ["phd", "ph\\.?\\s?d\\.?", "iu"],
  ["phd", "D\\.?\\s?Phil\\.?", "u"],
  ["phd", "doctor of philosophy|doctorate|doctoral degree|doktorgrad|doktortitel", "iu"],
  ["phd", "Dr\\.\\s?(?:rer\\.\\s?(?:nat|pol|oec)|phil|ing|med|jur)\\.", "u"],
  ["master", "(?<!scrum\\s{1,3})master(?:'s|’s)", "iu", true],
  ["master", "(?<!scrum\\s{1,3})masters", "iu", true],
  ["master", "(?<!scrum\\s{1,3})master(?=\\s+(?:of|in|degree|im|der|\\())", "iu", true],
  ["master", "master(?:studium|studiengang|abschluss)", "iu"],
  ["master", "M\\.?\\s?Sc\\.?|M\\.\\s?A\\.|M\\.\\s?S\\.|MBA|M\\.?\\s?Eng\\.?|M\\.?\\s?Phil\\.?|LL\\.\\s?M\\.?|M\\.\\s?Ed\\.", "u"],
  ["master", "(?:MA|MS)(?=\\s+(?:in\\s|\\(Hons))", "u"],
  ["master", "Diplom|Magister|Dipl\\.\\s?-?\\s?\\p{Lu}\\p{Ll}+\\.", "u"],
  // M.Tech, the Indian master's in engineering (Arjun's CV, HIR-661).
  ["master", "M\\.\\s?Tech\\.?|MTech", "u"],
  // The German state examination (teachers, lawyers, doctors, pharmacists): a master's
  // level qualification, and the drawer has no choice of its own for it (Lena's CV, HIR-661).
  ["master", "(?:Erstes|Zweites|Erste|Zweite|First|Second)?\\s?Staatsexamen|Staatsprüfung", "u"],
  ["bachelor", "bachelor(?:'s|’s|s)?", "iu", true],
  ["bachelor", "bachelor(?:studium|studiengang|abschluss)", "iu"],
  ["bachelor", "B\\.?\\s?Sc\\.?|B\\.\\s?A\\.|B\\.\\s?S\\.|BBA|B\\.?\\s?Eng\\.?|LL\\.\\s?B\\.|B\\.\\s?Ed\\.", "u"],
  ["bachelor", "(?:BA|BS)(?=\\s+(?:in\\s|\\(Hons))", "u"],
  ["bachelor", "B\\.\\s?Tech\\.?|BTech", "u"],
  ["bootcamp", "boot\\s?camp", "iu"],
].map(([level, src, flags, named]) => ({ level, re: new RegExp(word(src), flags.includes("g") ? flags : flags + "g"), named: !!named }));

// Words that mean the degree is not finished, when they come right after it (or "pursuing"
// / "current" right before it).
const IN_PROGRESS_AFTER = /(?<!\p{L})(present|now|today|ongoing|in progress|expected|candidate|student|heute|laufend|aktuell|voraussichtlich|derzeit|Doktorand(?:in)?)(?!\p{L})/iu;
const IN_PROGRESS_BEFORE = /(?<!\p{L})(pursuing|currently|current|studying|finishing|completing|angehende[rs]?)(?!\p{L})[^.\n]{0,15}$/iu;

// "of Science" after "Bachelor"/"Master" is the kind of degree. After it, the field.
const KIND_OF_DEGREE = /^\s*of\s+(?:Arts|Science|Sciences|Engineering|Fine Arts|Laws|Philosophy|Technology|Business Administration|Education)(?![\p{L}])/u;
// A bracket after the degree that is an abbreviation or an honours note, not a field:
// "(Hons)", "(B.Sc.)", "(M.A.)", "(FH)".
const SKIPPABLE_BRACKET = /^\s*\((?:hons\.?|honours|honors|[A-Z]{1,2}\.?\s?[A-Za-z]{0,4}\.?)\)/u;

// A field ends at any of these words: where it was studied, when, or the next section.
const FIELD_STOP = new Set(["at", "from", "an", "am", "bei", "with", "mit", "focus", "thesis", "university",
  "universität", "universitat", "universidad", "université", "uni", "hochschule", "fachhochschule", "college",
  "institute", "institut", "school", "academy", "akademie", "polytechnic", "tu", "hu", "fu", "lmu", "tum",
  "rwth", "kit", "eth", "epfl", "ucl", "summa", "magna", "cum", "grade", "gpa", "note", "abschlussnote",
  "graduated", "minor", "major", "specialisation", "specialization", "schwerpunkt", "berlin", "hamburg",
  "munich", "münchen", "frankfurt", "cologne", "köln", "stuttgart", "london", "paris", "madrid", "barcelona",
  "amsterdam", "vienna", "wien", "zurich", "zürich", "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug",
  "sep", "sept", "oct", "okt", "nov", "dec", "dez", "january", "february", "march", "april", "june", "july",
  "august", "september", "october", "november", "december", "januar", "februar", "märz", "mai", "juni", "juli",
  "oktober", "dezember", "present", "expected", "degree", ...SECTION_WORDS]);
const SCHOOL = /^(university|universität|universitat|universidad|université|universita|università|uni|hochschule|fachhochschule|college|institute|institut|school|academy|akademie|polytechnic|politecnico)$/i;
const CONNECTOR = new Set(["and", "und", "of", "for", "&", "in", "the"]);

// The field written after a degree, or "" when it cannot be read with confidence.
function fieldAfter(text, end, named) {
  let rest = text.slice(end, end + 120);
  if (/^-/.test(rest)) return "";                       // "Diplom-Informatiker": part of the name
  if (named) rest = rest.replace(KIND_OF_DEGREE, "");
  rest = rest.replace(/^\s*(?:degree|Degree|Abschluss)(?![\p{L}])/u, "");
  rest = rest.replace(SKIPPABLE_BRACKET, "");
  // After a comma comes the school as often as the field ("MBA, INSEAD"). A comma is read
  // as leading to the field only after a spelled-out degree ("Bachelor's degree, Journalism",
  // LinkedIn's form) and only when what follows names no school.
  const comma = /^\s*,(?=\s)/u.test(rest);
  if (comma && !named) return "";
  rest = rest.replace(/^\s*(?:in|of|im Fach|der|des|:|,|–|—|-)(?=\s)/u, "");
  const run = /^\s*([^,;|()\n•·/\d–—]*)/u.exec(rest)[1].split(/\s-\s/)[0];
  if (comma && run.split(/\s+/).some((w) => SCHOOL.test(w))) return "";
  const out = [];
  for (const w of run.split(/\s+/).filter(Boolean)) {
    if (FIELD_STOP.has(w.toLowerCase().replace(/[.:]$/, "")) || out.length === 6) break;
    if (DEGREES.some((d) => { d.re.lastIndex = 0; return d.re.test(w); })) break;
    out.push(w.replace(/[.:]$/, ""));
    if (/[.:]$/.test(w)) break;
  }
  while (out.length && CONNECTOR.has(out[out.length - 1].toLowerCase())) out.pop();
  if (!out.length || !/^\p{Lu}/u.test(out[0])) return "";
  return out.join(" ");
}

// Text cut at the first word that starts the next CV section ("Experience", ...), so a
// job's "2020 – present" is not read as the degree before it being unfinished.
function untilSection(s) {
  for (const w of s.matchAll(WORD_RE)) {
    if (/^\p{Lu}/u.test(w[0]) && SECTION_WORDS.has(w[0].toLowerCase())) return s.slice(0, w.index);
  }
  return s;
}

/**
 * The highest finished degree a CV names and its field as written:
 * { level: "phd" | "master" | "bachelor" | "bootcamp" | "", field }. Of several degrees at
 * the top level, the field is the first one written with a readable field.
 */
export function findDegree(cvText) {
  const text = typeof cvText === "string" ? cvText : "";
  const hits = [];
  for (const d of DEGREES) {
    d.re.lastIndex = 0;
    for (const m of text.matchAll(d.re)) hits.push({ level: d.level, at: m.index, end: m.index + m[0].length, named: d.named });
  }
  hits.sort((a, b) => a.at - b.at || b.end - a.end);
  const finished = hits.filter((h, i) => {
    const next = hits.find((o, j) => j > i && o.at >= h.end);
    // Spaces collapsed first: a CV that sets its dates flush right pads the line with spaces,
    // and "– expected 03/2027" must still be within reach (HIR-661, Mia's CV).
    const raw = text.slice(h.end, Math.min(h.end + 240, next ? next.at : Infinity)).replace(/[ \t]+/g, " ");
    const after = untilSection(raw.slice(0, 80));
    return !IN_PROGRESS_AFTER.test(after) && !IN_PROGRESS_BEFORE.test(text.slice(Math.max(0, h.at - 30), h.at));
  });
  if (!finished.length) return { level: "", field: "" };
  const top = Math.max(...finished.map((h) => DEGREE_ORDER.indexOf(h.level)));
  const level = DEGREE_ORDER[top];
  if (level === "bootcamp") return { level, field: "" };
  for (const h of finished.filter((x) => x.level === level)) {
    const field = fieldAfter(text, h.end, h.named);
    if (field) return { level, field };
  }
  return { level, field: "" };
}

// --- role --------------------------------------------------------------------------------

// The target role, read only from the CV's header: the part before its first section
// heading, where a CV states what the person is ("CHANDLER SHORTLIDGE / AI ENGINEER |
// Berlin"). Chandler, 8 Dec: his CV says "AI Engineer" on line two and the drawer still
// asked for a role. A title further down is a past job, not a target, so it is never read.
// One role must be named, or two joined as one title ("Junior Data Scientist / ML
// Engineer", "Data Scientist & ML Engineer"): then the first is taken (HIR-1024, Kofi's CV).
// Two roles apart from each other, or three, are left for the visitor. The labels are the
// drawer's own role choices.
const ROLE_PATTERNS = [
  ["AI engineer", /\b(?:ai|a\.i\.|llm|genai|generative ai|applied ai)\s+engineer\b/i],
  ["ML engineer", /\b(?:ml|machine[- ]learning|mlops)\s+engineer\b/i],
  ["Data scientist", /\bdata\s+scientist\b/i],
  ["LLM / applied scientist", /\b(?:applied|research|llm|ai|nlp)\s+scientist\b/i],
];
const HEADER_END = /\b(?:summary|profile|about me|skills|experience|professional experience|work experience|education|projects|selected projects|berufserfahrung|kenntnisse|ausbildung)\b\s*:?\s*(?:\n|$)/i;
// What may stand between two roles for them to be one title: a slash, "&", "and", "+".
const ROLE_JOIN = /^[ \t]*(?:\/|&|\+|and|und)[ \t]*$/i;

/** The role the CV's header names, as a drawer role label; "" when none, or several apart. */
export function findRole(cvText) {
  const text = cvText || "";
  const end = text.search(HEADER_END);
  const header = text.slice(0, end > 0 ? Math.min(end, 600) : 300);
  const hits = ROLE_PATTERNS.map(([role, re]) => ({ role, m: re.exec(header) }))
    .filter((h) => h.m).sort((a, b) => a.m.index - b.m.index);
  if (hits.length === 1) return hits[0].role;
  if (hits.length !== 2) return "";
  const [a, b] = hits;
  return ROLE_JOIN.test(header.slice(a.m.index + a.m[0].length, b.m.index)) ? a.role : "";
}

// --- production --------------------------------------------------------------------------

// Whether the CV says the person's own work ran in production (HIR-1024, Daniel's CV:
// "runs in production for ~40 analysts", "Production RAG assistant"). Only "yes" is ever
// read: a CV that says nothing leaves the question for the visitor, never "no". A false
// yes hides the jobs' "production experience required" warning, and a miss costs the
// visitor one click, so the reader asks for proof instead of trying to list every way of
// stating a wish (two reviews sent back such lists). A mention is one of:
//   - "in production", followed by a stop (punctuation, end, "for", "since", ...) or by
//     "environment(s)" — not "in production planning", a manufacturing job;
//   - deploy / ship / release / push ... to or into production;
//   - "production" (or "production-grade") right before a software noun ("production RAG
//     assistant", "production ML pipelines") — never "film production" or "production
//     assistant", which name no software.
// A mention answers yes only when its sentence also says the work was DONE:
//   - a work verb in the past or the present ("deployed", "built", "runs", "serves"), or
//     as the participle that opens a bullet ("Deploying and monitoring models in
//     production at Acme"). Never right after "to", "will", "would" and the like: "to
//     deploy", "aiming to deploy", "would love to ship", "plan to put" state an aim. A
//     bare "deploy / ship / release / push" and an -ing form further into the sentence
//     ("dream of deploying", "a course on shipping") are not proof either;
//   - or, for "in production", a time or a size right after ("since 2022", "for ~40
//     analysts"); for "production <software>", the mention opening the line, the way a
//     project is headed ("Production RAG assistant (LangChain, pgvector)").
// And never when the sentence
//   - has "not", "never", "no" or "without" just before the mention, or "never", "not
//     yet", "yet to", "none" or a contraction of "not" ("haven't", "didn't") earlier on;
//   - states an aim, a wish, a course or reading ("Eager to learn how to ...",
//     "Objective: ...", "Courses: Deploying ML Models to Production"), or goes on "for
//     the first time";
//   - only describes the subject ("a blog post on running models in production",
//     "Deploying models to production is my next step");
//   - names a trade that has its own "production" (film, music, a factory or plant), or
//     says "in production" with no software in the sentence ("Worked in production for
//     10 years as a machinist").
// Known misses, one click each: "Built a pipeline to deploy models to production" (the
// verb after "to"), "I deploy models to production" (bare verb), "Responsible for
// deploying models to production".
const IN_PRODUCTION = /(?<![\p{L}])in\s+production(?=\s*(?:$|[.,;:)!\n–—-]|(?:for|since|at|with|by|and|serving|across|on|to|environments?|use|today|now|daily)(?![\p{L}])))/iu;
// Only software verbs: "promoted / brought / moved / took ... to production" also name a
// job ("Promoted to Production Manager") or a film ("Brought the documentary to production").
// The first group is the verb as written, so its form can be read.
const TO_PRODUCTION = /(?<![\p{L}])(deploy\w*|ship\w*|releas\w*|push\w*)\s+(?:[\p{L}\p{N}-]+\s+){0,4}?(?:to|into)\s+production(?![\p{L}])(?!\s+(?:manager|managers|coordinator|team|line|lines|planning|plant|company)(?![\p{L}]))/iu;
const PRODUCTION_THING = /(?<![\p{L}])production(?:[- ](?:grade|ready))?\s+(?:(?:ml|ai|llm|llms|rag|genai|nlp|data|ml\/ai|search|recommendation|inference)\s+)*(?:rag|llm|llms|ml|ai|model|models|system|systems|pipeline|pipelines|service|services|api|apis|deployments?|applications?|apps?|chatbots?|agents?|code|software|backend|workloads?|clusters?|databases?|infrastructure)(?![\p{L}])/iu;
const PRODUCTION_RES = [IN_PRODUCTION, TO_PRODUCTION, PRODUCTION_THING];
const NOT_BEFORE = /(?<![\p{L}])(?:not|never|no|without|nicht|kein|keine)(?:\s+(?:yet|been|in|used|ever))*\s*$/iu;
// Earlier in the sentence: "never", "not yet", "yet to", "none", "cannot", "unable", "no
// experience", and every contraction of "not" (haven't, hasn't, hadn't, didn't, don't,
// doesn't, couldn't, wasn't, weren't ...), with a straight or curly apostrophe or none.
const NOT_IN_SENTENCE = /(?<![\p{L}])(?:never|not\s+yet|yet\s+to|none|nothing|cannot|unable|no\s+(?:[\p{L}-]+\s+)?experience|[\p{L}]+n['’]t|(?:have|has|had|did|do|does|could|was|were|wo|would|is|are|ca)nt)(?![\p{L}])/iu;

// Words that make a sentence an aim, a wish, a course or reading, not work done.
const AIM = /(?<![\p{L}])(?:learn|learning|eager|keen|looking|interested|interest|passionate|goal|goals|objective|aspiring|aspire|hope|hoping|want|wants|wanting|would like|would love|seeking|course|courses|udemy|coursera|certificate|bootcamp|studied|studying|workshop|tutorial|lecture|seminar|nanodegree|mooc|theory|curious|fascinated|enthusiastic|dream|dreams|dreaming|ambition|aim|aims|aiming|excited|motivated|wish|plan|plans|planning|ready\s+to|someday|one\s+day|soon|upcoming|next\s+step|towards?|headed|familiar|exposure|understanding|passion|prepare|preparing|book|books|blog|thesis|capstone|roadmap|mock|toy|(?:a|online|evening)\s+class|classes|simulat\w*|shadow\w*|awaiting)(?![\p{L}])/iu;
const FIELD_NAMES = /(?<![\p{L}])(?:machine|deep|reinforcement|statistical|federated|transfer)\s+learning(?![\p{L}])/giu;
const FIRST_TIME = /^[^.!?;\n]{0,40}(?<![\p{L}])first\s+time(?![\p{L}])/iu;
// Trades with a "production" of their own: "music production software", "production
// systems (SCADA) at a steel plant".
const OTHER_TRADE = /(?<![\p{L}])(?:film|films|movie|movies|documentary|music|video|videos|tv|television|theatre|theater|studio|steel|plant|factory|manufacturing|assembly|scada)(?![\p{L}])/iu;

// Proof the work was done: a work verb in the past or the present ...
const DID = /(?<![\p{L}])(?:deployed|shipped|released|pushed|ran|runs|run|served|serves|built|maintained|maintains|monitored|monitors|operated|operates|launched|hosted|hosts|supported|supports|scaled|scales|owned|owns|led|managed|manages|developed|created|implemented|delivered|put|rolled|migrated|debugged|optimi[sz]ed|improved|reduced|automated|integrated|designed|wrote|productioni[sz]ed|used|brought|took|moved|architected|engineered|powers|powered|handles|handled)(?![\p{L}])/giu;
// ... or the participle of one, which counts only where it opens the sentence.
const DOING = /^(?:deploying|shipping|releasing|pushing|running|serving|building|maintaining|monitoring|operating|launching|hosting|supporting|scaling|owning|leading|managing|developing|implementing|delivering|migrating|debugging|optimi[sz]ing|improving|automating|integrating|designing|writing|productioni[sz]ing|ships|deploys|releases|pushes)(?![\p{L}])/iu;
// Right after one of these a verb states an aim or a plan, not work done.
const AFTER_TO = /(?<![\p{L}])(?:to|will|would|could|can|should|shall|might|may|[\p{L}]+['’](?:d|ll))\s+(?:[\p{L}]+ly\s+)?(?:(?:be|get|have|have\s+been)\s+)?$/iu;
// A description of the subject, not work: "on running models", "for getting models".
const ABOUT_DOING = /(?<![\p{L}])(?:on|about|of|for|in|at|with)\s+[\p{L}]+ing(?![\p{L}])/iu;
// "Deploying models to production is my next step": the mention is a subject, not work.
const IS_AFTER = /^\s*(?:is|are|was|were|will|would|remains?)(?![\p{L}])/iu;
// "in production" alone is also where a machinist works: it needs software in the sentence.
const SOFTWARE = /(?<![\p{L}])(?:models?|assistants?|pipelines?|services?|systems?|apis?|apps?|applications?|recommenders?|chatbots?|bots?|agents?|rag|llms?|ml|ai|classifiers?|rankers?|features?|code|software|platforms?|engines?|tools?|dashboards?|products?|deployed|shipped|released|one|it|both|all|which|that)(?![\p{L}])/iu;
const TO_VERB_DONE = /^(?:deployed|shipped|released|pushed)$/i;
const TO_VERB_BARE = /^(?:deploy|ship|release|push)$/i;
const TIME_OR_SIZE_AFTER = /^\s*(?:since\s|for\s+(?:~|\d|over|about|around|more|nearly|[\p{L}]+\s+\d)|serving\s)/iu;
const LINE_START = /^[\s•*·–—-]*$/u;
const STOPS = [".", "!", "?", ";", "\n", "•"];

// The sentence around a mention: back to the last full stop, line break, bullet or ";"
// and on to the next, at most 120 characters each way.
function sentenceBefore(text, at) {
  const before = text.slice(Math.max(0, at - 120), at);
  const cut = Math.max(...STOPS.map((c) => before.lastIndexOf(c)));
  return before.slice(cut + 1);
}
function sentenceAfter(text, at) {
  const after = text.slice(at, at + 120);
  const cuts = STOPS.map((c) => after.indexOf(c)).filter((i) => i >= 0);
  return cuts.length ? after.slice(0, Math.min(...cuts)) : after;
}

// True when the words before a mention say work was done: the last work verb is no aim.
function saysDone(before) {
  const lead = before.replace(/^[\s•*·–—-]+/u, "").replace(/^(?:I|we)\s+/i, "");
  if (DOING.test(lead)) return true;
  // The last work verb is the one that governs the mention: "Built a demo that could run".
  const last = [...before.matchAll(DID)].pop();
  return Boolean(last) && !AFTER_TO.test(before.slice(0, last.index));
}

/** True when the CV says the person's work ran in production; false when it does not say. */
export function findProduction(cvText) {
  const text = typeof cvText === "string" ? cvText : "";
  for (const re of PRODUCTION_RES) {
    const g = new RegExp(re.source, re.flags + "g");
    for (const m of text.matchAll(g)) {
      const before = sentenceBefore(text, m.index);
      const after = sentenceAfter(text, m.index + m[0].length);
      const sentence = (before + m[0] + after).replace(FIELD_NAMES, " ");
      if (NOT_BEFORE.test(text.slice(Math.max(0, m.index - 30), m.index))) continue;
      if (NOT_IN_SENTENCE.test(before) || AIM.test(sentence) || OTHER_TRADE.test(sentence)) continue;
      const upToVerb = (re === TO_PRODUCTION ? before + m[1] : before).replace(FIELD_NAMES, " ");
      if (ABOUT_DOING.test(upToVerb) || IS_AFTER.test(after)) continue;
      if (FIRST_TIME.test(text.slice(m.index + m[0].length))) continue;
      let done = saysDone(before);
      if (re === TO_PRODUCTION) {
        if (TO_VERB_BARE.test(m[1]) || AFTER_TO.test(before)) continue;
        done = done || TO_VERB_DONE.test(m[1]) || saysDone(before + m[1]);
      } else if (re === IN_PRODUCTION) {
        done = (done || TIME_OR_SIZE_AFTER.test(text.slice(m.index + m[0].length))) && SOFTWARE.test(before);
      } else {
        done = done || LINE_START.test(before);
      }
      if (done) return true;
    }
  }
  return false;
}

// --- the whole CV ------------------------------------------------------------------------

/**
 * Role, languages, degree and production from a CV's text:
 * { role, languages, degree: { level, field }, production: true | false }.
 */
export function readCvProfile(cvText) {
  return { role: findRole(cvText), languages: findLanguages(cvText), degree: findDegree(cvText), production: findProduction(cvText) };
}

const DEGREE_SAID = { ...DEGREE_NAMES, bootcamp: "bootcamp" };

/**
 * The drawer's line after a CV is read: "CV read · 14 skills, 3 languages, a Bachelor's."
 * Names only what was found, so a CV with no languages says nothing about languages.
 */
export function cvSummary({ skills = 0, languages = 0, degree = "" }) {
  const parts = [];
  if (skills) parts.push(`${skills} skill${skills === 1 ? "" : "s"}`);
  if (languages) parts.push(`${languages} language${languages === 1 ? "" : "s"}`);
  if (DEGREE_SAID[degree]) parts.push(`a ${DEGREE_SAID[degree]}`);
  return parts.length ? `CV read · ${parts.join(", ")}.` : "CV read · nothing in it we could match.";
}

/**
 * Merge what a CV gave into a profile. Pure. Returns { profile, marks }, where `marks` says
 * which fields the CV filled, for the drawer's "from CV" mark:
 *   - skills and languages the profile lacks are added after its own (languages compared
 *     without case); nothing is removed;
 *   - a role named in the CV's header fills an empty role, never one already picked;
 *   - a CV that says the work ran in production answers "Shipped to production?" with yes,
 *     only while that question is unanswered (`productionPicked` false); a CV never
 *     answers no;
 *   - a Bachelor's, Master's or PhD replaces the profile's degree and field (the field
 *     only as the CV writes it, empty when unreadable). A bootcamp or no degree changes
 *     nothing: "None / bootcamp" is already the empty choice, and a CV that names no
 *     degree must not clear one the visitor picked.
 */
export function fillFromCv(profile, { role = "", skills = [], languages = [], degree = { level: "", field: "" }, production = false },
  { productionPicked = false } = {}) {
  const have = new Set(profile.skills);
  const addedSkills = skills.filter((id) => !have.has(id));
  const spoken = new Set(profile.languages.map((l) => l.toLowerCase()));
  const addedLanguages = languages.filter((l) => !spoken.has(l.toLowerCase()));
  const realDegree = ["bachelor", "master", "phd"].includes(degree.level);
  const answersProduction = production === true && !productionPicked;
  return {
    profile: {
      ...profile,
      skills: [...profile.skills, ...addedSkills],
      languages: [...profile.languages, ...addedLanguages],
      ...(realDegree ? { degree: degree.level, degree_field: degree.field || "" } : {}),
      // A role the visitor already picked is theirs: the CV only fills an empty one.
      ...(role && !profile.role ? { role } : {}),
      ...(answersProduction ? { production: true } : {}),
    },
    marks: { languages: addedLanguages.length > 0, degree: realDegree, role: Boolean(role && !profile.role), production: answersProduction },
    added: { skills: addedSkills.length, languages: addedLanguages.length },
  };
}
