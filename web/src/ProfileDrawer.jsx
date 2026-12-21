import { useEffect, useMemo, useRef, useState } from "react";
import Drawer from "./Drawer.jsx";
import { api, withRetry } from "./api.js";
import { LANGUAGES as CV_LANGUAGES, cvSummary, fillFromCv, readCvProfile } from "./cvProfile.js";
import { matchCvSkills } from "./cvSkills.js";
import { CvReadError, readCvFile } from "./cvText.js";
import { DEGREE_NAMES, SENIORITIES, cap } from "./format.js";
import { EMPTY } from "./profile.js";
import { pickSuggestions, suggestFilters } from "./suggest.js";

// What the account takes in the profile's free-text fields (app/account_data.py: LANGUAGES_MAX,
// LANGUAGE_CHARS, DEGREE_FIELD_CHARS). A profile past them is refused whole, so the drawer
// keeps inside them (HIR-1166).
export const LANGUAGES_MAX = 30;
export const LANGUAGE_CHARS = 60;
export const DEGREE_FIELD_CHARS = 200;

// "English, German" → ["English", "German"]: split on commas, trimmed, blanks and repeats
// (in any case) dropped, first spelling kept. What "+ Add a language" adds when a visitor
// types several at once. Each name is cut to LANGUAGE_CHARS, and at most LANGUAGES_MAX are kept.
export function parseLanguages(text) {
  const out = [];
  for (const raw of text.split(",")) {
    const name = raw.trim().slice(0, LANGUAGE_CHARS).trim();
    if (name && !out.some((l) => l.toLowerCase() === name.toLowerCase())) out.push(name);
  }
  return out.slice(0, LANGUAGES_MAX);
}

// The profile as the drawer saves it: its free text inside what the account takes, whatever
// filled it (typing, or a CV). Pure.
export function withinLimits(p) {
  return { ...p, languages: parseLanguages((p.languages || []).join(",")), degree_field: (p.degree_field || "").slice(0, DEGREE_FIELD_CHARS) };
}

const ROLES = ["AI engineer", "ML engineer", "Data scientist", "LLM / applied scientist", "Other"];

// What "+ Add a language" offers as you type: the language names the CV reader knows
// (HIR-670), in English. Names only, as on a CV (spec §7a: no levels). Not a closed list:
// a language missing here is added as typed.
export const LANGUAGES = Object.keys(CV_LANGUAGES);

// How many skills the search shows before you type: the most-asked-for ones.
const SEARCH_SHOWN = 12;
// How long a just-added skill and the suggestions that came in after it stay marked.
export const FLASH_MS = 1600;

// The CV line once a CV is read (Chandler's wording, 7 Dec): what was found, counted by
// HIR-670's summary ("14 skills, 3 languages, a Bachelor's."), then "Check them below.",
// or, when nothing matched, a plain way on.
export function cvLine({ skills, languages, degree }) {
  const said = cvSummary({ skills, languages, degree }).replace(/^CV read · /, "");
  const nothing = said === cvSummary({}).replace(/^CV read · /, "");
  return `${said} ${nothing ? "Fill in your profile below." : "Check them below."}`;
}

// The line under the drawer's title: where a saved profile is kept (spec §7a item 1, HIR-855).
// Signed in, a save also goes to the account (profile.js), so the line must say so. Signed
// out with accounts on, the spec's line; accounts off, or not yet known, the browser only.
// An account that refused the profile at sign-in (a skill since taken off the list, say) does
// not have it, so the line says this browser only, as the page's note does (HIR-959).
// `account` is what useAccount (account.js) reports: { enabled, user, profileRefused }. Pure.
export function savedWhere(account) {
  if (account?.user && account.profileRefused) return "Saved in this browser.";
  if (account?.user) return "Saved in this browser and in your account.";
  if (account?.enabled) return "Saved in this browser. Sign in to keep it on every device.";
  return "Saved in this browser.";
}

// The profile drawer (spec §7a, HIR-669). Top to bottom: the CV upload, "or add manually",
// then six numbered fields, and a footer whose one action, "Show my jobs", saves and closes.
// It stays inactive until a role and at least one level are picked.
//
// The CV is read in this browser and thrown away when the drawer closes: no endpoint, no
// model call, nothing stored (DECISIONS 2026-11-01). It fills skills, languages and the
// degree (HIR-670). Skills it added carry a "from CV" mark on their chip while the drawer
// is open; the languages and the degree each carry one by their heading until changed.
//
// One fixed width in every state (styles.css `.drawer`); long content wraps and the drawer
// scrolls. `startAtCv` (HIR-694): opened from an "Upload your CV" button elsewhere, the
// drawer focuses its own, so the next tap or Enter picks the file. `onShowJobs` is the
// page's half of "Show my jobs": back to the city's job list, sorted by Best match.
// `cities` is the city page's place, which the suggested skills are counted in (HIR-672);
// empty away from a city page, and they are then Berlin's. `account` (HIR-855) says whether
// the visitor is signed in, for the line under the title.
export default function ProfileDrawer({ onClose, profile, save, taxonomyList, startAtCv = false, onShowJobs, cities = [], account = null }) {
  // A new profile starts with no role picked. Only a CV whose header names one role fills
  // it (8 Dec); nothing else guesses it.
  const [p, setP] = useState(profile || { ...EMPTY, role: "" });
  // A new profile shows "Level" and "Choose" until picked; a saved one shows its answers.
  // (An empty degree is both "not picked" and "None / bootcamp" in the stored shape.)
  const [degreePicked, setDegreePicked] = useState(Boolean(profile));
  const [prodPicked, setProdPicked] = useState(Boolean(profile));
  const [freq, setFreq] = useState([]);
  const [searching, setSearching] = useState(false);
  const [q, setQ] = useState("");
  const [addingLang, setAddingLang] = useState(false);
  const [langQ, setLangQ] = useState("");
  const [cv, setCv] = useState(null);   // { reading } | { line } | { error }
  const [fromCv, setFromCv] = useState(() => new Set());   // skill ids the CV added
  // Whether the last CV filled the languages / the degree; cleared once that field changes.
  const [cvMarks, setCvMarks] = useState({ languages: false, degree: false });
  const fileRef = useRef(null);
  const cvButton = useRef(null);
  // The profile as it stands now. Reading a CV takes a few seconds and the visitor can keep
  // picking meanwhile; its results go on top of this, not the profile from before (HIR-854).
  const latest = useRef(p);
  useEffect(() => { latest.current = p; }, [p]);
  useEffect(() => {
    if (!startAtCv || !cvButton.current) return;
    cvButton.current.scrollIntoView?.({ block: "center" });
    cvButton.current.focus();
  }, [startAtCv]);
  useEffect(() => { withRetry(() => api.skills({ cities: [], seniorities: [], requirement: "all", window: "all" })).then((r) => setFreq(r.skills), () => {}); }, []);

  // The suggested skills (HIR-672): the role's most-asked skills in this city and how often
  // each is asked beside every other skill, fetched once per role and city; the ranking
  // against the profile is suggest.js's, in this browser, so adding a skill refills the row
  // with no request. If the request fails, the market's most-asked skills stand in.
  const asked = JSON.stringify(suggestFilters(p.role, cities));
  const [together, setTogether] = useState({ asked: null, pool: null, failed: false });
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => withRetry(() => api.skillsTogether(JSON.parse(asked)))).then(
      (pool) => { if (live) setTogether({ asked, pool, failed: false }); },
      () => { if (live) setTogether({ asked, pool: null, failed: true }); },
    );
    return () => { live = false; };
  }, [asked]);
  // A new role keeps the last role's suggestions on the row until its own arrive.
  const pool = together.failed ? { skills: freq, together: {} } : together.pool;
  const shownRef = useRef([]);
  const suggested = useMemo(() => {
    shownRef.current = pickSuggestions(pool, p.skills, shownRef.current);
    return shownRef.current;
  }, [pool, p.skills]);
  const poolNames = useMemo(() => Object.fromEntries((pool?.skills || []).map((s) => [s.skill_id, s.display])), [pool]);
  // After an add: the skill just added, and the row as it stood, so what came in is marked.
  const [flash, setFlash] = useState(null);   // { id, before: [ids] }
  useEffect(() => {
    if (!flash) return undefined;
    const t = setTimeout(() => setFlash(null), FLASH_MS); // guardrail: allow HR003: added-skill highlight flash timer
    return () => clearTimeout(t);
  }, [flash]);

  const names = useMemo(() => Object.fromEntries(taxonomyList.map((s) => [s.id, s.display])), [taxonomyList]);
  const have = new Set(p.skills);
  // The search's rows: the market's most-asked-for first, then the rest of the skill list;
  // skills already in the profile are left out (they are the filled chips above).
  const results = useMemo(() => {
    const seen = new Set(freq.map((s) => s.skill_id));
    const rest = taxonomyList.filter((s) => !seen.has(s.id)).map((s) => ({ skill_id: s.id, display: s.display, count: 0 }));
    const needle = q.trim().toLowerCase();
    const rows = [...freq, ...rest].filter((s) => !p.skills.includes(s.skill_id));
    return needle ? rows.filter((s) => s.display.toLowerCase().includes(needle) || s.skill_id.includes(needle)).slice(0, 20)
      : rows.slice(0, SEARCH_SHOWN);
  }, [freq, taxonomyList, q, p.skills]);

  async function onCvPick(e) {
    const file = e.target.files && e.target.files[0];
    if (fileRef.current) fileRef.current.value = "";   // so the same file can be re-picked
    if (!file) return;
    setCv({ reading: true });
    try {
      const text = await readCvFile(file);
      const { ids } = matchCvSkills(text, taxonomyList);
      const { role, languages, degree } = readCvProfile(text);
      const now = latest.current;
      const { profile: next, marks } = fillFromCv(now, { role, skills: ids, languages, degree });
      const added = next.skills.filter((id) => !now.skills.includes(id));
      latest.current = next;
      setP(next);
      setFromCv((s) => new Set([...s, ...added]));
      setCvMarks((m) => ({ languages: m.languages || marks.languages, degree: m.degree || marks.degree }));
      if (marks.degree) setDegreePicked(true);
      setCv({ line: cvLine({ skills: ids.length, languages: languages.length, degree: degree.level }) });
    } catch (err) {
      setCv({ error: err instanceof CvReadError ? err.message : "That file could not be read." });
    }
  }
  const pickCv = () => fileRef.current && fileRef.current.click();
  const cvRead = Boolean(cv?.line);

  const addSkill = (id) => {
    if (p.skills.includes(id)) return;
    setFlash({ id, before: suggested });
    setP((x) => (x.skills.includes(id) ? x : { ...x, skills: [...x.skills, id] }));
  };
  const dropSkill = (id) => setP((x) => ({ ...x, skills: x.skills.filter((s) => s !== id) }));
  const toggleLevel = (s) => setP((x) => ({ ...x, seniority: x.seniority.includes(s) ? x.seniority.filter((v) => v !== s) : SENIORITIES.filter((v) => v === s || x.seniority.includes(v)) }));
  const addLanguages = (text) => {
    const add = parseLanguages(text);
    if (!add.length) return;
    setCvMarks((m) => ({ ...m, languages: false }));
    setP((x) => ({ ...x, languages: parseLanguages([...x.languages, ...add].join(",")) }));
    setLangQ("");
  };
  const dropLanguage = (name) => { setCvMarks((m) => ({ ...m, languages: false })); setP((x) => ({ ...x, languages: x.languages.filter((l) => l !== name) })); };
  const onDegree = (patch) => { setCvMarks((m) => ({ ...m, degree: false })); setP((x) => ({ ...x, ...patch })); };
  const langNeedle = langQ.trim().toLowerCase();
  const langOffers = langNeedle
    ? LANGUAGES.filter((l) => l.toLowerCase().startsWith(langNeedle) && !p.languages.some((m) => m.toLowerCase() === l.toLowerCase())).slice(0, 6)
    : [];

  const ready = Boolean(p.role && p.seniority.length);
  const showJobs = () => { if (!ready) return; save(withinLimits(p)); onShowJobs?.(); onClose(); };
  const addedFromCv = p.skills.filter((id) => fromCv.has(id)).length;
  // After a CV is read, role and seniority are the fields still to answer, and the only
  // ones in colour while they are unanswered (the CV can't tell us either).
  const askRole = cvRead && !p.role;
  const askLevel = cvRead && !p.seniority.length;

  return (
    <Drawer title="Your profile" onClose={onClose} sub={savedWhere(account)}
      foot={<div className="actions profile-foot">
        <button type="button" className="btn show-jobs" disabled={!ready} onClick={showJobs}>Show my jobs</button>
        {!ready && <span className="dim">Pick a role and seniority first</span>}
        {profile && <button type="button" className="btn ghost clear" onClick={() => { save(null); onClose(); }}>Clear profile</button>}
      </div>}>
      <div className={`cv-box${cvRead ? " done" : ""}`}>
        {cvRead ? (
          <p className="cv-line" role="status">
            <b>CV read</b><span aria-hidden="true"> · </span>{cv.line}<span aria-hidden="true"> · </span>
            <button type="button" className="link more" onClick={pickCv}>Replace CV</button>
          </p>
        ) : (
          <>
            <button type="button" className="btn cv-up" disabled={cv?.reading} ref={cvButton} onClick={pickCv}>
              {cv?.reading ? "Reading…" : "Upload your CV"}
            </button>
            <p>Automatically add your skills, languages, degree and experience. Saved in this browser only.</p>
          </>
        )}
        {cv?.error && <p className="cv-err" role="alert">{cv.error}</p>}
        <input ref={fileRef} type="file" accept=".pdf,.docx,.txt,.md" onChange={onCvPick}
          style={{ display: "none" }} aria-hidden="true" tabIndex={-1} />
      </div>

      <div className="or-line"><span>or add manually</span></div>

      <div className={`field${askRole ? " ask" : ""}`}>
        <label htmlFor="role">1 · Target role</label>
        {askRole && <span className="help">We couldn't figure it out. Please add it below.</span>}
        <select id="role" value={p.role} onChange={(e) => setP((x) => ({ ...x, role: e.target.value }))}>
          <option value="" disabled hidden>Choose a role</option>
          {ROLES.map((r) => <option key={r}>{r}</option>)}
        </select>
      </div>

      <div className={`field${askLevel ? " ask" : ""}`} role="group" aria-labelledby="lvl-label">
        <span className="label" id="lvl-label">2 · Seniority</span>
        <span className="help">Any level you'd apply for.</span>
        <div className="levels">
          {SENIORITIES.map((s) => (
            <button key={s} type="button" className="opt" aria-pressed={p.seniority.includes(s)} onClick={() => toggleLevel(s)}>{cap(s)}</button>
          ))}
        </div>
      </div>

      <div className="field">
        <span className="label">
          {cvRead || p.skills.length ? "3 · Skills" : "3 · Your skills"}
          {addedFromCv > 0 && <span className="dim"> · {addedFromCv} added from your CV</span>}
        </span>
        <span className="help">Filled: in your profile. Outlined: often asked in your role; tap to add.</span>
        <div className="skillbox">
          <div className="chips mine">
            {!p.skills.length && !searching && <span className="dim placeholder">Python, SQL, etc.</span>}
            {p.skills.map((id) => (
              <button key={id} type="button" className={`chip have${flash?.id === id ? " added" : ""}`} aria-pressed="true" title="Tap to remove" onClick={() => dropSkill(id)}>
                <span className="tick" aria-hidden="true">✓</span>{names[id] || id}
                {fromCv.has(id) && <small className="cv-mark">from CV</small>}
              </button>
            ))}
            {suggested.map((id) => (
              <button key={id} type="button" className={`chip suggest${flash && !flash.before.includes(id) ? " fresh" : ""}`}
                aria-pressed="false" title="Often asked in your role; tap to add" onClick={() => addSkill(id)}>
                <span className="plus" aria-hidden="true">+</span>{names[id] || poolNames[id] || id}
              </button>
            ))}
            <button type="button" className="chip-add" aria-expanded={searching} onClick={() => setSearching((o) => !o)}>+ Choose more</button>
          </div>
          {searching && (
            <div className="skill-search">
              <input id="sq" type="search" placeholder="Python, SQL, etc." aria-label="Search skills" autoFocus
                value={q} onChange={(e) => setQ(e.target.value)} />
              <div className="chips results">
                {results.map((s) => (
                  <button key={s.skill_id} type="button" className="chip" onClick={() => addSkill(s.skill_id)}>
                    <span className="plus" aria-hidden="true">+</span>{s.display}{s.count > 0 && <small>{s.count}</small>}
                  </button>
                ))}
                {!results.length && <span className="dim">No skill matches “{q}”.</span>}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="field" role="group" aria-labelledby="lang-label">
        <span className="label" id="lang-label">4 · Languages{cvMarks.languages && <small className="cvmark">from CV</small>}</span>
        <div className="chips langs">
          {p.languages.map((l) => (
            <span key={l} className="chip lang">{l}
              <button type="button" className="x-chip" aria-label={`Remove ${l}`} onClick={() => dropLanguage(l)}>✕</button>
            </span>
          ))}
          {!addingLang && <button type="button" className="link more" onClick={() => setAddingLang(true)}>+ Add a language</button>}
        </div>
        {addingLang && (
          <div className="lang-add">
            <input id="lang" type="text" placeholder="e.g. Spanish" aria-label="Add a language" autoFocus value={langQ}
              onChange={(e) => setLangQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addLanguages(langQ); } }} />
            {langOffers.length > 0 && (
              <div className="chips">
                {langOffers.map((l) => (
                  <button key={l} type="button" className="chip" onClick={() => addLanguages(l)}><span className="plus" aria-hidden="true">+</span>{l}</button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="field">
        <span className="label" id="deg-label">5 · Degree{cvMarks.degree && <small className="cvmark">from CV</small>}</span>
        <div className="grid2 deg-row">
          <select id="deg" aria-label="Degree level" value={p.degree || (degreePicked ? "none" : "")}
            onChange={(e) => { setDegreePicked(true); onDegree({ degree: e.target.value === "none" ? "" : e.target.value }); }}>
            <option value="" disabled hidden>Level</option>
            <option value="none">None / bootcamp</option>
            {Object.entries(DEGREE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input id="dfield" type="text" placeholder="Field" aria-label="Field of study" maxLength={DEGREE_FIELD_CHARS} value={p.degree_field}
            onChange={(e) => onDegree({ degree_field: e.target.value })} />
        </div>
      </div>

      <div className="field">
        <label htmlFor="prod">6 · Shipped to production?</label>
        <select id="prod" value={prodPicked ? (p.production ? "yes" : "no") : ""}
          onChange={(e) => { setProdPicked(true); setP((x) => ({ ...x, production: e.target.value === "yes" })); }}>
          <option value="" disabled hidden>Choose</option>
          <option value="yes">Yes</option>
          <option value="no">No</option>
        </select>
      </div>
    </Drawer>
  );
}
