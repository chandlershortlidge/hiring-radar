import { useEffect, useMemo, useRef, useState } from "react";
import Drawer from "./Drawer.jsx";
import { api, withRetry } from "./api.js";
import { matchCvSkills } from "./cvSkills.js";
import { CvReadError, readCvFile } from "./cvText.js";
import { DEGREE_NAMES, SENIORITIES, cap } from "./format.js";
import { EMPTY } from "./profile.js";

// "English, German" → ["English", "German"]: split on commas, trimmed, blanks and repeats
// (in any case) dropped, first spelling kept. What "+ Add a language" adds when a visitor
// types several at once.
export function parseLanguages(text) {
  const out = [];
  for (const raw of text.split(",")) {
    const name = raw.trim();
    if (name && !out.some((l) => l.toLowerCase() === name.toLowerCase())) out.push(name);
  }
  return out;
}

const ROLES = ["AI engineer", "ML engineer", "Data scientist", "LLM / applied scientist", "Other"];

// What "+ Add a language" offers as you type. Names only, as on a CV (spec §7a: no levels).
// Not a closed list: a language missing here is added as typed.
export const LANGUAGES = ["English", "German", "French", "Spanish", "Italian", "Portuguese", "Dutch", "Polish",
  "Russian", "Ukrainian", "Turkish", "Arabic", "Hebrew", "Persian", "Hindi", "Urdu", "Bengali", "Chinese", "Japanese",
  "Korean", "Vietnamese", "Indonesian", "Swedish", "Danish", "Norwegian", "Finnish", "Czech", "Slovak", "Hungarian",
  "Romanian", "Bulgarian", "Greek", "Croatian", "Serbian"];

// How many skills the search shows before you type: the most-asked-for ones.
const SEARCH_SHOWN = 12;

// The CV line once a CV is read (Chandler's wording, 7 Dec). The CV fills skills only until
// Profile 3/6 reads languages and degree, so the line names skills only.
export function cvSummary(found) {
  if (!found) return "No skills found. Add them below.";
  return `${found} skill${found === 1 ? "" : "s"}. Check them below.`;
}

// The profile drawer (spec §7a, HIR-669). Top to bottom: the CV upload, "or add manually",
// then six numbered fields, and a footer whose one action, "Show my jobs", saves and closes.
// It stays inactive until a role and at least one level are picked.
//
// The CV is read in this browser and thrown away when the drawer closes: no endpoint, no
// model call, nothing stored (DECISIONS 2026-11-01). It fills skills only, and those carry a
// "from CV" mark while the drawer is open.
//
// One fixed width in every state (styles.css `.drawer`); long content wraps and the drawer
// scrolls. `startAtCv` (HIR-694): opened from an "Upload your CV" button elsewhere, the
// drawer focuses its own, so the next tap or Enter picks the file. `onShowJobs` is the
// page's half of "Show my jobs": back to the city's job list, sorted by Best match.
export default function ProfileDrawer({ onClose, profile, save, taxonomyList, startAtCv = false, onShowJobs }) {
  // A new profile starts with no role picked: the role is never guessed (spec §7a).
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
  const [cv, setCv] = useState(null);   // { reading } | { found, added } | { error }
  const [fromCv, setFromCv] = useState(() => new Set());
  const fileRef = useRef(null);
  const cvButton = useRef(null);
  useEffect(() => {
    if (!startAtCv || !cvButton.current) return;
    cvButton.current.scrollIntoView?.({ block: "center" });
    cvButton.current.focus();
  }, [startAtCv]);
  useEffect(() => { withRetry(() => api.skills({ cities: [], seniorities: [], requirement: "all", window: "all" })).then((r) => setFreq(r.skills), () => {}); }, []);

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
      const added = ids.filter((id) => !p.skills.includes(id));
      setP((x) => ({ ...x, skills: [...x.skills, ...added] }));
      setFromCv((s) => new Set([...s, ...added]));
      setCv({ found: ids.length, added: added.length });
    } catch (err) {
      setCv({ error: err instanceof CvReadError ? err.message : "That file could not be read." });
    }
  }
  const pickCv = () => fileRef.current && fileRef.current.click();
  const cvRead = cv?.found !== undefined;

  const addSkill = (id) => setP((x) => (x.skills.includes(id) ? x : { ...x, skills: [...x.skills, id] }));
  const dropSkill = (id) => setP((x) => ({ ...x, skills: x.skills.filter((s) => s !== id) }));
  const toggleLevel = (s) => setP((x) => ({ ...x, seniority: x.seniority.includes(s) ? x.seniority.filter((v) => v !== s) : SENIORITIES.filter((v) => v === s || x.seniority.includes(v)) }));
  const addLanguages = (text) => {
    const add = parseLanguages(text);
    if (!add.length) return;
    setP((x) => ({ ...x, languages: parseLanguages([...x.languages, ...add].join(",")) }));
    setLangQ("");
  };
  const dropLanguage = (name) => setP((x) => ({ ...x, languages: x.languages.filter((l) => l !== name) }));
  const langNeedle = langQ.trim().toLowerCase();
  const langOffers = langNeedle
    ? LANGUAGES.filter((l) => l.toLowerCase().startsWith(langNeedle) && !p.languages.some((m) => m.toLowerCase() === l.toLowerCase())).slice(0, 6)
    : [];

  const ready = Boolean(p.role && p.seniority.length);
  const showJobs = () => { if (!ready) return; save(p); onShowJobs?.(); onClose(); };
  const addedFromCv = p.skills.filter((id) => fromCv.has(id)).length;
  // After a CV is read, role and seniority are the fields still to answer, and the only
  // ones in colour while they are unanswered (the CV can't tell us either).
  const askRole = cvRead && !p.role;
  const askLevel = cvRead && !p.seniority.length;

  return (
    <Drawer title="Your profile" onClose={onClose} sub="Saved only on this device."
      foot={<div className="actions profile-foot">
        <button type="button" className="btn show-jobs" disabled={!ready} onClick={showJobs}>Show my jobs</button>
        {!ready && <span className="dim">Pick a role and seniority first</span>}
        {profile && <button type="button" className="btn ghost clear" onClick={() => { save(null); onClose(); }}>Clear profile</button>}
      </div>}>
      <div className={`cv-box${cvRead ? " done" : ""}`}>
        {cvRead ? (
          <p className="cv-line" role="status">
            <b>CV read</b><span aria-hidden="true"> · </span>{cvSummary(cv.found)}<span aria-hidden="true"> · </span>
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
              <button key={id} type="button" className="chip have" aria-pressed="true" title="Tap to remove" onClick={() => dropSkill(id)}>
                <span className="tick" aria-hidden="true">✓</span>{names[id] || id}
                {fromCv.has(id) && <small className="cv-mark">from CV</small>}
              </button>
            ))}
            {/* Profile 5/6 puts 4–6 suggested skills here, between yours and "+ Choose more". */}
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
        <span className="label" id="lang-label">4 · Languages</span>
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
        <span className="label">5 · Degree</span>
        <div className="grid2">
          <select id="deg" aria-label="Degree level" value={p.degree || (degreePicked ? "none" : "")}
            onChange={(e) => { setDegreePicked(true); setP((x) => ({ ...x, degree: e.target.value === "none" ? "" : e.target.value })); }}>
            <option value="" disabled hidden>Level</option>
            <option value="none">None / bootcamp</option>
            {Object.entries(DEGREE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input id="dfield" type="text" placeholder="Field" aria-label="Field of study" value={p.degree_field}
            onChange={(e) => setP((x) => ({ ...x, degree_field: e.target.value }))} />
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
