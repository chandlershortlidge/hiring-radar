// A job's own page at /jobs/{id}: the stored posting, served by us, so the link keeps
// working after the employer takes the original down. Draws the same pane as the city
// page's opened job (JobList.jsx Detail: match box, Apply and Save, fact boxes, skills,
// the posting text), with the flag for whoever may flag.
//
// Does NOT re-fetch the original, edit the text, or check whether the original is still up.

import { useEffect, useState } from "react";
import { api } from "./api.js";
import { startTiming } from "./errorReports.js";
import { fit } from "./profile.js";
import { useSaved } from "./saved.js";
import { Detail } from "./JobList.jsx";
import { useFlag } from "./FlagButton.jsx";
import { jobPageView } from "./flagView.js";

export default function JobPage({ id, onBack, profile, taxonomy, demand = null, onAddToProfile, onRemoveFromProfile, onOpenProfile }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [savedIds, toggleSaved] = useSaved();
  // "Doesn't belong here" (HIR-226). From this page the flag records the page itself: no
  // filter decided that the job is shown here.
  const flag = useFlag(id, d?.flagged, jobPageView);

  useEffect(() => {
    let live = true;
    setD(null); setError(null);
    const done = startTiming("job.open");
    api.job(id).then((r) => { if (live) { setD(r); done(); } }).catch((e) => { if (live) { setError(e.message); done(false); } });
    return () => { live = false; };
  }, [id]);

  useEffect(() => {
    const before = document.title;
    if (d) document.title = `${d.company} · ${d.title} · Hiring Radar`;
    return () => { document.title = before; };
  }, [d]);

  const back = (e) => { e.preventDefault(); onBack(); };

  if (error) {
    return (
      <main className="main page">
        <a href="/" onClick={back}>← All jobs</a>
        <section className="card"><div className="empty">{error === "no such job" ? `There is no job #${id}.` : error}</div></section>
      </main>
    );
  }
  if (!d) return <main className="main page"><a href="/" onClick={back}>← All jobs</a><section className="card"><div className="empty dim">Loading…</div></section></main>;

  const cov = profile ? fit(profile, d, demand) : null;
  return (
    <main className="main page">
      <a href="/" onClick={back}>← All jobs</a>
      <section className="card" aria-labelledby="job-title">
        <Detail job={d} d={d} profile={profile} taxonomy={taxonomy} cov={cov} flag={flag}
          saved={savedIds.includes(d.id)} onSave={() => toggleSaved(d.id)} onAddToProfile={onAddToProfile} onRemoveFromProfile={onRemoveFromProfile} onOpenProfile={onOpenProfile} />
      </section>
    </main>
  );
}
