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
// read a role from anywhere but the CV's header, read seniority or production experience,
// or call a model.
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

// Every spelling in lower case → its canonical name: a typed entry is read in any case.
const ANY_CASE = new Map([...SPELLING].map(([s, name]) => [s.toLowerCase(), name]));

// A mention that says the person does not speak the language, or speaks only a beginner's
// amount (HIR-790): "No German", "German: none", "German (A2)", "basic German",
// "Französisch – Grundkenntnisse". Such a mention never adds the language, because a
// listed language counts as spoken and German on the profile shows the German-required
// jobs. Read only right next to the name, in two places, each judged on its own:
//   - after it: the bracket ("German (learning, A2)", "German language (A2)"), the words
//     after a colon or dash up to the next comma, line or language ("German: level A2"),
//     or else the next word ("German A1");
//   - before it: the last few words, up to a comma, line or language, through filler such
//     as "knowledge of", "level" or "a little" ("A2 level German", "can't speak German").
// Each place is judged by one rule, `currentLevel` (HIR-1063): the level the person has
// now decides, and a level they are working towards is ignored.
const NOT_SPOKEN = new Set(["no", "none", "not", "nil", "without", "kein", "keine", "keinerlei", "ohne", "nein", "nicht"]);
const BEGINNER = new Set(["a1", "a2", "basic", "basics", "beginner", "beginners", "elementary", "learning",
  "little", "rudimentary", "grundkenntnisse", "grundlagen", "anfänger", "anfängerin", "anfängerkenntnisse",
  "rudimentär", "lerne"]);
// "native" and its kin: "not native" still speaks it.
const NATIVE = new Set(["native", "nativ", "mother", "muttersprache", "muttersprachlich", "muttersprachler",
  "muttersprachlerin"]);
const SPOKEN = new Set([...NATIVE, "fluent", "fluently", "fließend", "bilingual", "verhandlungssicher",
  "proficient", "advanced", "business", "professional", "intermediate", "conversational", "fortgeschritten",
  "b1", "b2", "c1", "c2"]);
// Words that may stand between a level and the name before it: "basic knowledge of German".
const FILLER = new Set(["knowledge", "kenntnisse", "skills", "of", "in", "level", "niveau", "a", "bit", "s",
  "speak", "speaking", "spoken", "language"]);
const CANT = /(?<![\p{L}\p{N}])(?:can['’]?t|cannot|don['’]?t|doesn['’]?t)(?![\p{L}\p{N}])/giu;
// "No" words that, as the next word after a name, start a phrase about something else.
const LEADS_ON = new Set(["no", "not", "nicht"]);
const isLanguage = (w) => ANY_CASE.has(w.toLowerCase());

// A level written straight after one of these words, with only a space between, is not
// the level the person has: it is the one they are working towards ("learning C1",
// "aiming for B2", "Ziel B2") or the one they say they lack ("not B2"). A comma, dash or
// full stop in between makes it their own: in "learning, A2" the A2 is what they have.
const NOT_THEIR_LEVEL = new RegExp(
  "(?<![\\p{L}\\p{N}])(learning|lerne|towards|aiming(?:[ \\t]+for)?|target|goal|ziel|angestrebt|" +
  [...NOT_SPOKEN].join("|") + ")[ \\t]+[abc][12](?![\\p{L}\\p{N}])", "giu");
const dropOtherLevels = (s) => s.replace(NOT_THEIR_LEVEL, "$1");

/**
 * The level one place beside a language name states for the person now: "spoken",
 * "shallow" (none, or a beginner's amount), or null when the place says neither. Every
 * place `notReallySpoken` reads goes through here, typed or from a CV, so a wording means
 * the same wherever it stands (HIR-1063):
 *   1. a CEFR level straight after a goal word or a "no" word is dropped (above);
 *   2. if a CEFR level is left, the highest one decides: A1 and A2 are shallow, B1 and
 *      above spoken, whatever other words stand beside it;
 *   3. with none left, the words decide: a speaking word ("fluent", "native", and "not
 *      native") beats a beginner or "no" word beside it, and "not fluent" is shallow.
 * Not handled: a place whose highest level is not the person's own ("A2 spoken, B2
 * reading") reads as the higher one.
 */
function currentLevel(place) {
  const ws = words(dropOtherLevels(place));
  const cefr = ws.filter(isCefr).map((w) => w.toLowerCase()).sort();
  if (cefr.length) return cefr[cefr.length - 1] >= "b1" ? "spoken" : "shallow";
  let spoken = false, shallow = false;
  for (let i = 0; i < ws.length; i++) {
    const w = ws[i].toLowerCase(), next = (ws[i + 1] || "").toLowerCase();
    if (NOT_SPOKEN.has(w) && NATIVE.has(next)) { spoken = true; i++; }
    else if (NOT_SPOKEN.has(w) && SPOKEN.has(next)) { shallow = true; i++; }
    else if (SPOKEN.has(w)) spoken = true;
    else if (NOT_SPOKEN.has(w) || BEGINNER.has(w)) shallow = true;
  }
  return spoken ? "spoken" : shallow ? "shallow" : null;
}

// Where a phrase next to a name ends: its level is read up to here and no further, so in
// "German: A2. Native English speaker." the "Native" is English's.
const PHRASE_END = /[,;.\n|•·()/:–—]|\s-\s/;

function notReallySpoken(text, at, len) {
  const tidy = (s) => s.replace(CANT, " not ");
  // The place after the name.
  const after = tidy(text.slice(at + len, at + len + 80));
  const paren = /^\s*(?:language\s+|sprache\s+)?\(([^()]{0,60})\)/iu.exec(after);
  const sep = !paren && /^\s*[:–—-]\s*/u.exec(after);
  let said = "";
  if (paren) {
    // The whole bracket: "German (learning, A2)", "German (B2 – learning C1)".
    said = paren[1];
  } else if (sep) {
    const rest = after.slice(sep[0].length).split(PHRASE_END)[0];
    const ws = [];
    for (const w of words(rest)) { if (isLanguage(w) || ws.length >= 6) break; ws.push(w); }
    said = ws.join(" ");
  } else {
    // The next word, unless a language follows it: in "Hindi Basic German" (a one-line pdf),
    // "Basic" is German's level, not Hindi's. "no", "not" and "nicht" next are not read:
    // they lead into something else ("Deutsch nicht Muttersprache" is "not native", which
    // speaks it; "German no certificate"). The words that only mean "none" are read:
    // "German none" is "German: none".
    const next = /^[ \t]+([\p{L}\p{N}]+)(?:[ \t]+([\p{L}\p{N}]+))?/u.exec(after);
    if (next && !LEADS_ON.has(next[1].toLowerCase()) && !isLanguage(next[2] || "")) said = next[1];
  }
  // The place before the name: back through filler to one level word, and a "no" word
  // right before it ("not fluent in German"). A second level word belongs to the language
  // before: in "English fluent basic German", "fluent" is English's.
  // A level being worked towards is dropped first, so the walk back does not pick it up
  // as the level held: "learning B2 German".
  const sameItem = dropOtherLevels(tidy(text.slice(Math.max(0, at - 40), at))).split(/[,;\n|•]/).pop();
  const before = sameItem.split(PHRASE_END).pop();
  const ws = [];
  let level = false;
  for (const w of words(before).reverse()) {
    const lw = w.toLowerCase();
    if (isLanguage(w) || ws.length >= 4) break;
    if (FILLER.has(lw)) { if (level) break; ws.unshift(w); continue; }
    if (!NOT_SPOKEN.has(lw) && !BEGINNER.has(lw) && !SPOKEN.has(lw)) break;
    if (level) { if (NOT_SPOKEN.has(lw)) ws.unshift(w); break; }
    level = true;
    ws.unshift(w);
  }
  const saidBefore = ws.join(" ");
  // The two places are one statement about this language ("B2 German (learning C1)"), so
  // they are judged together. Not when another language is named earlier in the same list
  // item: in a one-line CV, "English fluent German basic" or "Englisch – verhandlungssicher
  // Deutsch – Grundkenntnisse", the speaking word in front may be the other language's, so
  // there each place is judged alone and a beginner's level in either one leaves the
  // language out.
  if (words(sameItem).some(isLanguage)) return currentLevel(said) === "shallow" || currentLevel(saidBefore) === "shallow";
  return currentLevel(`${saidBefore}, ${said}`) === "shallow";
}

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

// --- the whole CV ------------------------------------------------------------------------

/** Role, languages and degree from a CV's text: { role, languages, degree: { level, field } }. */
export function readCvProfile(cvText) {
  return { role: findRole(cvText), languages: findLanguages(cvText), degree: findDegree(cvText) };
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
 *     degree must not clear one the visitor picked.
 */
export function fillFromCv(profile, { role = "", skills = [], languages = [], degree = { level: "", field: "" } }) {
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
    },
    marks: { languages: addedLanguages.length > 0, degree: realDegree, role: Boolean(role && !profile.role) },
    added: { skills: addedSkills.length, languages: addedLanguages.length },
  };
}
