// The "About the data" page (HIR-665): for people, in plain words, where the jobs come from,
// how a posting becomes a list of skills, and what the match percentage is. Before it the
// only explanation was /llms.txt, written for AI agents. Reached from the footer and from
// the link under an opened job's match ring.
// Does NOT: quote counts or scores. They change every day; a page that states them goes
// stale. The README carries the measured figures.
import { LOW_MATCH } from "./profile.js";

export function AboutPage({ onBack, backHref = "/" }) {
  const back = (e) => { e.preventDefault(); onBack(); };
  const low = Math.round(LOW_MATCH * 100);
  return (
    <main className="main page about-page">
      <a href={backHref} onClick={back}>← Back</a>
      <section className="card" aria-labelledby="about-title">
        <h1 id="about-title">About the data</h1>

        <h2>Where the jobs come from</h2>
        <p>Hiring Radar collects AI and data job postings from company job boards (such as
          Greenhouse, Ashby, and Lever) and from public job feeds. It checks them every day,
          adds new postings, and marks a job closed when its posting is taken down.</p>
        <p>When a posting comes from a company board, Apply sends you straight to the employer;
          when it comes from a job feed, Apply links to that source's listing. Every job shows
          the destination site under the Apply button before you click.</p>

        <h2>How a posting becomes a list of skills</h2>
        <p>A language model reads each posting and picks the skills it asks for from one fixed
          list of skills, so the same skill always has the same name. For each skill it notes
          whether the posting lists it as required or as nice-to-have, and keeps the sentence
          it came from.</p>
        <p>We check the model against a set of real postings whose skills were also listed by
          hand, and spot-check its answers. Every change to the model or its instructions is
          measured against that set before it goes live.</p>

        <h2>How the match works</h2>
        <p>The match percentage is the share of a job's required skills that are in your
          profile: required skills you have, divided by the required skills the job lists.
          When a job accepts any one of several skills, such as "Python or Java", having one of
          them counts.</p>
        <p>Below {low}% the job shows "Low match" instead of a number. A job whose posting lists
          no required skills has no percentage.</p>
        <p>The match looks at skills only. German, seniority, degree and production experience
          are not part of the number: each job shows its seniority and degree on its own (and
          German in European cities, or salary in US ones), and you can filter the job list by
          any of them. Nice-to-have skills are not part of it either.</p>

        <h2>Your profile</h2>
        <p>Your profile stays in this browser, and in your account if you sign in. The match is
          worked out in your browser, not on our server.</p>

        <h2>Open source</h2>
        <p>The full skill list, model instructions, and accuracy checks are public on{" "}
          <a href="https://github.com/chandlershortlidge/hiring-radar" target="_blank" rel="noopener noreferrer">GitHub</a>.</p>
        <p>Aggregated skill-demand statistics are licensed under{" "}
          <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>;
          {" "}original job postings remain the property of their employers.</p>
      </section>
    </main>
  );
}
