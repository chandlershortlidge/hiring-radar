// Language spellings and "not spoken / beginner" checks shared between profile.js
// (reading typed languages in the profile) and cvProfile.js (reading CV text). Kept in
// its own tiny module so profile.js does not pull in the full CV parser at startup.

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
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const WORD_RE = /[\p{L}\p{N}]+/gu;
const words = (s) => s.match(WORD_RE) || [];

// Every spelling, as written and in capitals, → its canonical name.
export const SPELLING = new Map();
for (const [name, others] of Object.entries(LANGUAGES)) {
  for (const s of [name, ...others]) { SPELLING.set(s, name); SPELLING.set(s.toUpperCase(), name); }
}

const NOT_SPOKEN = new Set(["no", "none", "not", "nil", "without", "kein", "keine", "keinerlei", "ohne", "nein"]);
const BEGINNER = new Set(["a1", "a2", "basic", "basics", "beginner", "beginners", "elementary", "learning",
  "grundkenntnisse", "grundlagen", "anfänger", "anfängerin", "anfängerkenntnisse"]);
const shallow = (w) => NOT_SPOKEN.has(w.toLowerCase()) || BEGINNER.has(w.toLowerCase());
const SHALLOW_BEFORE = new RegExp(`(?<!${L})(?:${[...NOT_SPOKEN, ...BEGINNER].map(esc).join("|")})` +
  "\\s+(?:(?:knowledge|kenntnisse|skills)\\s+(?:of|in)\\s+)?$", "iu");

export function notReallySpoken(text, at, len) {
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
