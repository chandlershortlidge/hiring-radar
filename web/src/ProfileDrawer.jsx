import { useEffect, useMemo, useRef, useState } from "react";
import Drawer from "./Drawer.jsx";
import { api, withRetry } from "./api.js";
import { cvSummary, fillFromCv, readCvProfile } from "./cvProfile.js";
import { matchCvSkills } from "./cvSkills.js";
import { CvReadError, readCvFile } from "./cvText.js";
import { DEGREE_NAMES, SENIORITIES, cap } from "./format.js";
import { EMPTY } from "./profile.js";

// "English, German" → ["English", "German"]: split on commas, trimmed, blanks and repeats
// (in any case) dropped, first spelling kept.
export function parseLanguages(text) {
  const out = [];
  for (const raw of text.split(",")) {
    const name = raw.trim();
    if (name && !out.some((l) => l.toLowerCase() === name.toLowerCase())) out.push(name);
  }
  return out;
}

const ROLES = ["AI engineer", "ML engineer", "Data scientist", "LLM / applied scientist", "Other"];

// Role → seniority → skill chips ordered by how often the market asks for them. No score:
// the profile is a set of taxonomy ids, and matching is set overlap.
//
// Seniority is any of Junior / Mid / Senior, languages a typed list, the degree a level
// and a field (HIR-668). These controls are a stop-gap: Profile 2/6 rebuilds the drawer.
// The level buttons sit in `.levels`, not `.pchips`: the site watch clicks the first
// `.pchips .pchip` and expects a skill.
//
// A CV can pre-tick those chips (HIR-14) and fill the languages and the degree (HIR-670),
// each of those two marked "from CV" until the visitor changes it. It is read in this
// browser and thrown away when the drawer closes — no endpoint, no model call, nothing stored (DECISIONS 2026-11-01), so
// the drawer's "nothing is uploaded" promise stays true.
// `startAtCv` (HIR-694): opened from the job list's "Upload your CV" card, the drawer
// scrolls to its CV button and focuses it, so the next tap or Enter picks the file.
export default function ProfileDrawer({ onClose, profile, save, taxonomyList, startAtCv = false }) {
  const [p, setP] = useState(profile || EMPTY);
  // The languages box keeps what is typed ("English, " mid-word) and stores the list.
  const [langs, setLangs] = useState((profile || EMPTY).languages.join(", "));
  // Which fields the last CV filled; a field loses its "from CV" mark once it is changed.
  const [fromCv, setFromCv] = useState({ languages: false, degree: false });
  const onLangs = (text) => { setLangs(text); setFromCv((m) => ({ ...m, languages: false })); setP((x) => ({ ...x, languages: parseLanguages(text) })); };
  const onDegree = (patch) => { setFromCv((m) => ({ ...m, degree: false })); setP((x) => ({ ...x, ...patch })); };
  const toggleLevel = (s) => setP((x) => ({ ...x, seniority: x.seniority.includes(s) ? x.seniority.filter((v) => v !== s) : SENIORITIES.filter((v) => v === s || x.seniority.includes(v)) }));
  const levelChips = (
    <>
      <button type="button" className="pchip" aria-pressed={!p.seniority.length} onClick={() => setP((x) => ({ ...x, seniority: [] }))}>Any</button>
      {SENIORITIES.map((s) => (
        <button key={s} type="button" className="pchip" aria-pressed={p.seniority.includes(s)} onClick={() => toggleLevel(s)}>{cap(s)}</button>
      ))}
    </>
  );
  const [freq, setFreq] = useState([]);
  const [q, setQ] = useState("");
  const [cv, setCv] = useState(null);   // { reading } | { summary, any } | { error }
  const fileRef = useRef(null);
  const cvButton = useRef(null);
  useEffect(() => {
    if (!startAtCv || !cvButton.current) return;
    cvButton.current.scrollIntoView?.({ block: "center" });
    cvButton.current.focus();
  }, [startAtCv]);
  useEffect(() => { withRetry(() => api.skills({ cities: [], seniorities: [], requirement: "all", window: "all" })).then((r) => setFreq(r.skills), () => {}); }, []);

  const have = new Set(p.skills);
  const ordered = useMemo(() => {
    const seen = new Set(freq.map((s) => s.skill_id));
    const rest = taxonomyList.filter((s) => !seen.has(s.id)).map((s) => ({ skill_id: s.id, display: s.display, count: 0 }));
    const all = [...freq, ...rest];
    const needle = q.trim().toLowerCase();
    const rows = needle ? all.filter((s) => s.display.toLowerCase().includes(needle) || s.skill_id.includes(needle)) : all;
    // Selected first, each group keeping its frequency order: a skill the CV ticked must be
    // visible without searching for it, even when the market rarely asks for it.
    const picked = new Set(p.skills);
    return [...rows.filter((s) => picked.has(s.skill_id)), ...rows.filter((s) => !picked.has(s.skill_id))];
  }, [freq, taxonomyList, q, p.skills]);

  async function onCvPick(e) {
    const file = e.target.files && e.target.files[0];
    if (fileRef.current) fileRef.current.value = "";   // so the same file can be re-picked
    if (!file) return;
    setCv({ reading: true });
    try {
      const text = await readCvFile(file);
      const { ids } = matchCvSkills(text, taxonomyList);
      const { languages, degree } = readCvProfile(text);
      const { profile: next, marks } = fillFromCv(p, { skills: ids, languages, degree });
      setP(next);
      if (marks.languages) setLangs(next.languages.join(", "));
      setFromCv((m) => ({ languages: m.languages || marks.languages, degree: m.degree || marks.degree }));
      setCv({
        summary: cvSummary({ skills: ids.length, languages: languages.length, degree: degree.level }),
        any: Boolean(ids.length || languages.length || degree.level),
      });
    } catch (err) {
      setCv({ error: err instanceof CvReadError ? err.message : "That file could not be read." });
    }
  }
  const toggle = (id) => setP((x) => ({ ...x, skills: have.has(id) ? x.skills.filter((s) => s !== id) : [...x.skills, id] }));
  const shown = q ? ordered : ordered.slice(0, 40);

  return (
    <Drawer title="Your profile" onClose={onClose}
      sub="Stays in this browser. Used to show which required skills you cover; nothing is scored or uploaded."
      foot={<div className="actions"><button type="button" className="btn primary" onClick={() => { save(p); onClose(); }}>Save</button>
        {profile && <button type="button" className="btn" onClick={() => { save(null); onClose(); }}>Clear profile</button>}
        <span className="dim" style={{ marginLeft: "auto" }}>{p.skills.length} skills</span></div>}>
      <div className="grid2">
        <div className="field"><label htmlFor="role">Role family</label>
          <select id="role" value={p.role} onChange={(e) => setP({ ...p, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></div>
        <div className="field" role="group" aria-label="Levels you're targeting"><span className="label">Levels you're targeting</span>
          <div className="levels">{levelChips}</div></div>
        <div className="field"><label htmlFor="deg">Highest degree{fromCv.degree && <small className="cvmark">from CV</small>}</label>
          <select id="deg" value={p.degree || ""} onChange={(e) => onDegree({ degree: e.target.value })}>
            <option value="">None / bootcamp</option>{Object.entries(DEGREE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
        <div className="field"><label htmlFor="dfield">Field of study</label>
          <input id="dfield" type="text" placeholder="e.g. Journalism" value={p.degree_field}
            onChange={(e) => onDegree({ degree_field: e.target.value })} /></div>
        <div className="field"><label htmlFor="langs">Languages{fromCv.languages && <small className="cvmark">from CV</small>}</label>
          <input id="langs" type="text" placeholder="e.g. English, German" value={langs} onChange={(e) => onLangs(e.target.value)} /></div>
        <div className="field"><label htmlFor="prod">Shipped to production?</label>
          <select id="prod" value={p.production ? "yes" : "no"} onChange={(e) => setP({ ...p, production: e.target.value === "yes" })}>
            <option value="no">No</option><option value="yes">Yes</option></select></div>
      </div>
      <div className="field">
        <label htmlFor="sq">Skills you have</label>
        <span className="help">Ordered by how often postings ask for them. Pick what you could defend in an interview — 10 to 15 is plenty.</span>
        <input id="sq" type="search" placeholder="Search the taxonomy" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="field">
        <div className="actions">
          <button type="button" className="btn" disabled={cv?.reading} ref={cvButton}
            onClick={() => fileRef.current && fileRef.current.click()}>
            {cv?.reading ? "Reading…" : "Fill from your CV"}
          </button>
          <input ref={fileRef} type="file" accept=".pdf,.docx,.txt,.md" onChange={onCvPick}
            style={{ display: "none" }} aria-hidden="true" tabIndex={-1} />
        </div>
        <span className="help">
          Fills in the skills, languages and degree your CV names, for you to correct. Read in this browser only — the
          file is not uploaded, not sent to a model, and not kept. PDF, .docx or plain text.
        </span>
        {cv?.error && <span className="help" role="alert">{cv.error}</span>}
        {cv?.summary && (
          <span className="help" role="status">
            {cv.summary} {cv.any ? "Check them below — a CV only matches what it spells out." : "Fill in your profile by hand below."}
          </span>
        )}
        {cv?.summary && (
          <div className="pchips" style={{ marginTop: 8 }}>
            <span className="help" style={{ flexBasis: "100%" }}>
              Which levels are you targeting? The CV doesn't say — pick all that fit, or Any.
            </span>
            {levelChips}
          </div>
        )}
      </div>
      <div className="pchips">
        {shown.map((s) => (
          <button key={s.skill_id} type="button" className="pchip" aria-pressed={have.has(s.skill_id)} onClick={() => toggle(s.skill_id)}>
            {s.display}{s.count > 0 && <small>{s.count}</small>}
          </button>
        ))}
        {!shown.length && <span className="dim">No skill matches “{q}”.</span>}
      </div>
      {!q && ordered.length > 40 && <span className="dim" style={{ fontSize: 12.5 }}>Showing the 40 most-asked-for. Search to find the rest.</span>}
    </Drawer>
  );
}
