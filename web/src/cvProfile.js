// CV text → the languages it lists and the highest finished degree with its field, to
// pre-fill the profile next to the skills cvSkills.js finds (HIR-670, spec §7a items 2, 7, 8).
// Runs in the browser and nowhere else, like cvSkills.js: no model, no upload, nothing kept.
//
// Does: find language names the CV lists, as one canonical English name each ("Deutsch" →
// "German"); find the highest degree (PhD > Master's > Bachelor's, a bootcamp below them)
// and the field written after it; write the drawer's one-line summary; merge all of it
// into a profile.
//
// Does NOT: keep a level next to a language (names only; a beginner level or "No German"
// leaves the language out, HIR-790), guess a field it cannot see,
// read a role from anywhere but the CV's header, read seniority, answer "Shipped to
// production?" with No or from anything but the owner's own deploy (HIR-1115), or call a model.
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
// "After completing" / "Since finishing" is a degree already done (HIR-1064).
const IN_PROGRESS_BEFORE = /(?<!\p{L})(pursuing|currently|current|studying|(?<!(?:after|since|upon)\s+)(?:finishing|completing)|angehende[rs]?)(?!\p{L})[^.\n]{0,15}$/iu;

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

// --- shipped to production ---------------------------------------------------------------

// "Shipped to production?" is answered Yes only when the CV's owner is the one who did it
// (HIR-1115). Three earlier readers (HIR-1024) looked for production words and then tried
// to rule out the wrong ones with lists, and every review found a new way through: "eager
// to deploy", "production-ready code", "supported engineers who deployed". This reader goes
// the other way: it accepts two sentence shapes and nothing else.
//
//   1. A clause that OPENS with the owner's verb, past or "-ing", and reaches "in", "into"
//      or "to production" within a few words: "Deployed the churn model to production",
//      "- Shipping and monitoring models in production", "I have released three services
//      into production". A CV leaves out "I", so a verb at the start of a clause is the
//      owner's; a verb anywhere else ("engineers who deployed", "aiming to deploy", "how
//      companies deploy") belongs to someone or something else and is never read.
//   2. A sentence that opens with the owner building something and then says it runs in
//      production: "Built two RAG assistants…; one runs in production" (Daniel's CV).
//      Only "it", "one", "both" or "each" may run it, never "the team that runs…".
//
// The sentence is then thrown out when it says no ("not", "never", "-n't", "yet",
// "without"), says the owner only helped ("supported", "assisted", "helped", "under",
// "alongside", …), or is about a course, a factory or a film. "Production" must be written
// in lower case and stand alone: "Deploying ML Models to Production" is a course title, and
// "production-ready" / "production-grade" describe a standard, not a thing that ran.
// A miss costs the visitor one click; a wrong Yes hides the "production experience
// required" warning on the jobs that need it. So every doubt reads as "not said". The
// reader never answers No.

// Either case for the first letter: "Deployed" at a bullet's start, "deployed" after "I".
const anyCase = (alts) => alts.split("|").map((w) => `[${w[0].toUpperCase()}${w[0]}]${w.slice(1)}`).join("|");
// Not "pushed" or "put": "Pushed for testing in production", "Put emphasis on uptime in
// production" are not a deploy. Not "ran into" or "running into": a problem met, not a run.
const DONE_VERB = anyCase("deployed|deploying|shipped|shipping|released|releasing|launched|launching|" +
  "rolled\\s+out|rolling\\s+out") + "|(?:" + anyCase("ran|running") + ")(?!\\s+into)";
// Optional "I", "I have", "I've", "Have", and one adverb ("Successfully", "Also") before it.
const OWNER = `(?:(?:I|I\\s+have|I've|Have|have)\\s+)?(?:(?:[A-Za-z]+ly|${anyCase("also|then|later")})\\s+)?`;
const LOWER_PRODUCTION = "production(?![-\\p{L}])";
// Shape 1: the verb, up to eight words (no clause-joining word among them), then the place.
const RELATIVE = "who|whom|whose|that|which|where|when|how|while|whilst|whereas|so|because|but|to";
const DID_IT = new RegExp(
  `^${OWNER}(?:${DONE_VERB})(?![\\p{L}])` +
  `(?:\\s+(?!(?:${RELATIVE})(?![\\p{L}]))[\\p{L}\\p{N}&/'’,()+#.~-]+){0,8}?` +
  `\\s+(?:in|into|to)\\s+${LOWER_PRODUCTION}`, "u");
// Shape 2: the owner built it, and "it / one / both / each" runs in production.
const BUILT = anyCase("built|developed|created|designed|wrote|engineered|implemented|delivered");
const IT_RUNS = new RegExp(
  `^${OWNER}(?:${BUILT})(?![\\p{L}])[^]*?(?<![\\p{L}])(?:it|one|both|each)\\s+(?:now\\s+|still\\s+)?` +
  `(?:runs|run|is\\s+running|are\\s+running|has\\s+been\\s+running|have\\s+been\\s+running|is\\s+live|are\\s+live|went\\s+live)` +
  `\\s+(?:in|into)\\s+${LOWER_PRODUCTION}`, "u");

// Anything in the same sentence that undoes it.
const UNDONE = new RegExp("(?<![\\p{L}])(?:not|never|no|none|nothing|without|yet|" +
  // someone else did it, or the owner only helped
  "supported|supporting|assisted|assisting|helped|helping|under|alongside|shadowed|shadowing|observed|" +
  "watched|team|teams|colleagues|engineers|others|someone|by|peers|mentor|mentors|" +
  // an aim, a wish, a course
  "aim|aiming|aspiring|eager|keen|hope|hoping|want|wanting|plan|planning|looking|goal|objective|" +
  "interested|interest|interests|learn|" +
  // "learning" as studying, not "machine learning"
  "(?<!(?:machine|deep|reinforcement|transfer|federated|statistical|active|online|representation)\\s+)learning|" +
  "studying|study|next|like|love|skill|skills|" +
  "course|courses|udemy|coursera|tutorial|workshop|certificate|certification|" +
  // a practice project, not a production system
  "side|hobby|personal|capstone|hackathon|bootcamp|kaggle|thesis|class|semester|homework|" +
  // not software
  "factory|plant|manufacturing|shift|shifts|steel|warehouse|film|films|movie|documentary|music|" +
  "theatre|theater|tv|video|album|albums|song|songs|record|podcast|book|career|" +
  // "production" as a department or a job
  "manager|management|line|lines|planning|design|designer|company|assistant|crew|studio|coordinator|house)(?![\\p{L}])|n['’]t(?![\\p{L}])", "iu");

// The text cut into sentences: at ". ", "! ", "? ", a blank line, a bullet mark at the start
// of a line or a round one mid-line (a pdf joins lines with spaces), or a line break before
// a capital letter (a pdf's bullets often lose their mark).
// Other line breaks are a wrapped line and are read as a space.
function sentences(text) {
  return text
    .split(/(?<=[.!?])\s+|\n\s*\n|\n[ \t]*(?:[-–—•*·▪◦‣●]|\d+[.)])[ \t]+|\n[ \t]*(?=\p{Lu})|\s[•▪◦‣●]\s/u)
    .map((s) => s.replace(/^[\s\-–—•*·▪◦‣●]+/u, "").replace(/\s+/g, " ").trim())
    .filter(Boolean);
}

/** True when the CV says its owner deployed, shipped, released or ran something in or to production. */
export function findProduction(cvText) {
  const text = typeof cvText === "string" ? cvText : "";
  // The heading the current sentence sits under ("Currently learning", "Interests", "Next
  // steps"): when it undoes, so does every line under it, until the next heading.
  let underUndoingHeading = false;
  for (const sentence of sentences(text)) {
    if (isHeading(sentence)) { underUndoingHeading = UNDONE.test(sentence); continue; }
    if (underUndoingHeading) continue;
    // Anything in the sentence that undoes it counts, not only in the clause: "Running in
    // production: none yet", "Currently learning: deploying models to production".
    if (UNDONE.test(sentence)) continue;
    // A question ("Deployed to production? Not yet.") is never an answer.
    if (/\?$/.test(sentence)) continue;
    if (IT_RUNS.test(sentence)) return true;
    if (sentence.split(/\s*[;:]\s*/).some((clause) => DID_IT.test(clause) && !ING_SUBJECT.test(clause))) return true;
  }
  return false;
}

// A short line with no sentence ending and no verb of its own: a heading or a job's title
// line ("Currently learning", "EXPERIENCE", "Backend Engineer — Bank 2020 – present").
function isHeading(sentence) {
  return words(sentence).length <= 7 && !/[.!?]$/.test(sentence) && !DID_IT.test(sentence) && !IT_RUNS.test(sentence);
}

// An "-ing" verb that is the sentence's subject, not the owner's work: "Deploying models to
// production is the next skill I am learning".
const ING_SUBJECT = /^\S+ing(?![\p{L}])[^]*(?<![\p{L}])(?:is|are|was|were|remains|seems)(?![\p{L}])/iu;

// --- the whole CV ------------------------------------------------------------------------

/**
 * Role, languages, degree and production from a CV's text:
 * { role, languages, degree: { level, field }, production: true | false }. `production`
 * false means "not said", never "No".
 */
export function readCvProfile(cvText) {
  return { role: findRole(cvText), languages: findLanguages(cvText), degree: findDegree(cvText),
    production: findProduction(cvText) };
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
 *   - a Bachelor's, Master's or PhD replaces the profile's degree and field (the field
 *     only as the CV writes it, empty when unreadable). A bootcamp or no degree changes
 *     nothing: "None / bootcamp" is already the empty choice, and a CV that names no
 *     degree must not clear one the visitor picked;
 *   - a CV that says its owner shipped to production answers "Shipped to production?"
 *     Yes, only while the question is unanswered (`productionPicked` false). A CV never
 *     answers No, and never changes an answer already given (HIR-1115).
 */
export function fillFromCv(profile, { role = "", skills = [], languages = [], degree = { level: "", field: "" }, production = false },
  { productionPicked = true } = {}) {
  const have = new Set(profile.skills);
  const addedSkills = skills.filter((id) => !have.has(id));
  const spoken = new Set(profile.languages.map((l) => l.toLowerCase()));
  const addedLanguages = languages.filter((l) => !spoken.has(l.toLowerCase()));
  const realDegree = ["bachelor", "master", "phd"].includes(degree.level);
  return {
    profile: {
      ...profile,
      skills: [...profile.skills, ...addedSkills],
      languages: [...profile.languages, ...addedLanguages],
      ...(realDegree ? { degree: degree.level, degree_field: degree.field || "" } : {}),
      // A role the visitor already picked is theirs: the CV only fills an empty one.
      ...(role && !profile.role ? { role } : {}),
      ...(production && !productionPicked ? { production: true } : {}),
    },
    marks: { languages: addedLanguages.length > 0, degree: realDegree, role: Boolean(role && !profile.role),
      production: Boolean(production && !productionPicked) },
    added: { skills: addedSkills.length, languages: addedLanguages.length },
  };
}
