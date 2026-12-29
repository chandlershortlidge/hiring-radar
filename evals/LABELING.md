# Labeling guide

How a Golden is labeled. **Frozen**: changing a rule here changes what the Goldens mean,
so it invalidates every stored eval result. Treat an edit as a release decision, record it
in DECISIONS.md, and relabel the affected Goldens in the same change.

A Golden is a job description plus a list of expected criteria, one per skill:
`{skill_id, requirement, raw_text}`.

## What counts as a skill

From `taxonomy/README.md`, which is the source of truth:

> A skill is something a candidate can have and a job can ask for: a language, framework,
> tool, platform, technique, or technical practice. Spoken languages, degrees, years of
> experience, domain knowledge, and soft skills are not skills here.

**The CV test** (`HIR-247`, Chandler 2026-11-11): when deciding whether a phrase counts as
a skill worth charting, ask whether a developer or engineer would write it, or something
close to it, on their CV. If yes, keep it; if no, drop it. This test does not invent new
taxonomy ids or override the broad-skill rule below.

Label only skills the candidate is asked to have — requirements, qualifications, "nice to
have" lists, or a dedicated tech-stack section (a stack-only tool is `nice_to_have`, rule 4
below). A technology that appears only in the
responsibilities or the company description is not labeled unless the candidate is also
asked for it. One exception (HIR-920, Chandler, 2026-12-16): in a job board's short summary
that asks the candidate for nothing, the skills named in the description of the work are
labeled, all `nice_to_have`. Concrete technologies given as examples ("e.g.", "such as", in parentheses)
are skills in their own right; how required each one is, is set under alternative_group
below ("An example is never required by itself").

### Broad and specific skills

Some taxonomy entries are broader than others (`cloud` over `aws`, `llms` over `rag`,
`containerization` over `docker`). Label what the text names, at the level it names it:

- **The text names a broad skill and specific ones → label each.** "cloud platforms (GCP,
  AWS, or Azure)" names the broad skill and three specific ones, so it is four criteria:
  `cloud`, `gcp`, `aws`, `azure` (golden_001).
- **Never add a broad or parent skill the text does not ask for.** "DevOps tools (e.g.
  Docker)" is `docker` alone — not `containerization`, which the posting never names
  (golden_001). A specific skill does not imply its parents.
- The broad skill's own `raw_text` must name it. If the only phrase you can quote names
  the specific skill, the broad one is not asked for.

This matches extraction rule 3 in `PRINCIPLES` (`app/extract.py`), deliberately: a Golden
that silently adds parents would score the extractor against a rule it is not given.

### A broad skill counts only when named

Added 2026-11-30 (HIR-87, Chandler's decision). A skill is credited only when the posting
names it, or names something that clearly is that skill: a listed spelling, a translation,
a plain synonym. **A broad skill is never credited because the text implies it.**

- **AI/ML means classic machine learning**, distinct from LLM work. It counts when the text
  names machine learning, or AI and ML together ("AI/ML", "KI/ML", "AI and machine
  learning", "Applied AI"). A bare "AI" or "KI" does not name it: "AI solutions",
  "KI-Projekte", "knowledge of Artificial Intelligence" get no `ai-ml`. "Build LLM features"
  is `llms`, not `ai-ml`.
- **Software engineering** counts from "software engineering", "software development",
  "Softwareentwicklung", "building software systems". Not from "coding", "programming",
  "an engineering foundation", "software-related projects", or a job title in a
  years-of-experience line ("3+ years as a software engineer").
- **AI deployment** counts when the text names deploying, or bringing into production, an
  AI or ML system ("deploying LLM applications", "brought them to production").

Chandler, 16 Nov 2026: "A skill is credited only when the posting names it, or names
something that clearly is that skill; a broad skill is never credited because it is
implied." (`decisions/2026-11-30-hir-87-broad-skill-only-when-named.md`)

### A skill described in other words

When a posting describes a skill in other words instead of naming it ("operating ML models
in production" for `mlops`, "post-training" for `fine-tuning`), the skill counts — by adding
that phrase to `taxonomy/skills.json` as an alias of the skill, so "label what the text
names" above still holds. Both conditions must be met:

1. **The phrase sits in a section that asks the candidate for something**: requirements,
   qualifications, nice-to-have, or a tech-stack section. The same words under
   responsibilities or in the company description still don't count.
2. **The phrase clearly means that skill.** If it is only loosely related, leave it out.
   A word spelled like a skill that means something else in the posting does not name it,
   and neither does an abbreviation that stands for something else in the posting's field
   (HIR-541).

Chandler, 20 Nov 2026: "Count them. Where a posting describes a skill in other words instead
of naming it, add that phrase as another spelling of the skill, so 'label what the text
names' still holds." (`decisions/2026-11-20-hir-384-skill-described-in-other-words.md`)

`skill_id` must exist in `taxonomy/skills.json`. If no entry fits, the skill belongs in
the taxonomy first — the Golden never invents an id.

## requirement: `required` or `nice_to_have`

Four rules, in order of precedence:

1. **The section heading sets the default.** A heading that marks its section optional —
   "Nice to have", "Bonus", "Strongly Preferred", "Preferred qualifications" — makes every
   item under it `nice_to_have`, until the next heading. A heading that marks its section
   as requirements, or no heading at all, defaults to `required`. A single qualification
   heading reading `"DESIRABLE CANDIDATES"` does not make its whole list `nice_to_have`
   (`HIR-375`, Chandler 2026-11-19): each bullet stays `required` unless the bullet itself
   carries an optional marker (e.g. `"strongly preferred"`, `"a plus"`, `"nice to have"`).

   **A part scoped to a more senior level counts as optional** (HIR-541, 2026-12-19). A
   heading, line or clause that asks something only of a level above the lowest level the
   posting invites ("Senior level:", "for senior candidates") makes its skills
   `nice_to_have`: a candidate at the lower level can be hired without them. A skill also
   asked for without that scope keeps that ask's label. Example (golden_006, "AI Engineer
   (all levels)"): the bullet that opens "Senior Level:" names RAG, fine-tuning and
   evaluation, so `rag`, `fine-tuning` and `evaluation` are `nice_to_have`.
2. **An inline marker on the item overrides the heading**, in either direction. The markers
   are: preferred, plus, bonus, nice to have, ideally, is an advantage.
   - **Ranking inside one requirement vs softening an addition** (`HIR-244`, Chandler
     2026-11-10): a marker that ranks options inside a single required demand keeps every
     option `required` (`"Strong programming skills in Python (preferred), R, Spark, SQL"`
     — all four are `required`). A marker that softens an addition on top of the ask makes
     only the addition `nice_to_have` (`"Strong knowledge of SQL (preferably Redshift,
     Snowflake, BigQuery)"` — `sql` stays `required`, the three products are
     `nice_to_have`; `"Strong programming skills, ideally in Python or Java"` — `python`
     and `java` are `nice_to_have`, `golden_017`).
3. **Wanting a skill is not having it.** Wording that asks *only* for *appetite* toward the
   skill makes it `nice_to_have`, whatever the heading says. The appetite words are: eager
   to, eagerness to, interest in, interested in, keen to, curious about, excited by, hungry
   to, willing to learn, ready to learn, readiness to learn — and in German: Interesse an,
   Lust auf. A line asking solely for interest, eagerness, curiosity, or readiness to learn
   ("eager to dive deep into X", "Interest in X", "curious about X", "readiness to learn it")
   stays `nice_to_have`.

   - **Exception — "experience or interest" under a requirements heading (`HIR-349`, Option 2,
     approved 2026-12-15):** when a line under a requirements heading asks for experience
     **or** a strong interest / eagerness in a skill (`"initial experience or a very strong
     interest in X"`, `"Strong Interest or Experience with X"`, `"Erfahrung oder großes
     Interesse an X"`, `"hands-on experience building with X, or are eager to"`), the skill
     counts as **`required`**, because the posting requires one of the two and both name X.
     An inline optional marker on the same line (`"idealerweise"`, `"a plus"`) still
     overrides to `nice_to_have` under rule 2, and a line under an optional heading stays
     `nice_to_have` under rule 1.

   Three limits, all of them real cases in the answer key:

   - **The appetite has to govern the skill itself.** "You have basic knowledge of ML
     libraries (e.g., scikit-learn) and are eager to dive deep into LangChain, LLM
     orchestration, and vector databases" asks for scikit-learn and only *wants* the other
     three: `scikit-learn` stays `required`, the rest are `nice_to_have` (golden_020).
   - **An extra clause about deepening a skill the posting already asks for does not soften
     it.** "Hands-on exposure to LLM and agentic ecosystems … and eagerness to deepen this
     expertise" is `required` — the exposure is asked for (golden_014).
   - **The company's enthusiasm is not the candidate's appetite.** "we'd love to hear from
     you" changes no label (golden_038).

   Where a label rests on this rule, **`raw_text` must include the appetite phrase**. A
   quote trimmed to the bare skill list hides the words that decide the label, which is
   exactly how four of these criteria were mislabeled before HIR-178.
4. **A tool named only in the company's own tech stack is `nice_to_have`.** Changed
   2026-11-21 (HIR-389, Chandler's decision; it replaces "an unmarked tech-stack item is
   required"). A section describing the company's tools — "Our stack", "Tech stack", "We
   work with…", "Our tools", "In unseren Projekten verwenden wir…" — says what the company
   runs, not what the candidate must bring.

   - **Asked for elsewhere too → the ask decides.** If the tool is also named in a
     requirements section, that mention sets the label, by rules 1–3; the stack mention
     adds nothing.
   - **An explicit word in the stack section still decides:** "you'll need", "must",
     "required" → `required`.
   - **A stack line inside a requirements list is a requirement**, not a stack section:
     "Experience with our stack: Python, Postgres" under a requirements heading is
     `required`.
   - **The company's opening paragraph counts the same.** A tool named only where the
     company describes what it runs ("we work … primarily on AWS") is `nice_to_have`. A
     sentence describing the candidate sought ("engineers skilled in X") is an ask, not the
     company's tools.

   Example 1 — stack section after the requirements (golden_072): the requirements ask
   for TypeScript and/or Python; a later "OUR TECH STACK" lists "Database: MySQL,
   PostgreSQL". `mysql` and `postgresql` are `nice_to_have`.

   Example 2 — a tool in both places (golden_085): "Very strong software engineering
   background: Experience in TypeScript and React" is a requirement, and "Tech stack:
   TypeScript, React, …" repeats them. `typescript` and `react` stay `required`, quoting
   the requirement. "Bonus if you have an experience working with LLM APIs" plus "LLM APIs"
   in the stack: the ask is marked optional, so `llms` is `nice_to_have`.

   Example 3 — a stack block that is the only thing under a requirements heading
   (golden_003): under "Role Requirements" stands only "Tech stack you will work with:"
   and its list. It names itself a stack and asks for nothing, so it is a stack section,
   not a requirements list: Docling, LiteLLM and Phoenix are `nice_to_have`. LangGraph and
   AWS are asked for elsewhere, "preferably" and "ideally", so they are `nice_to_have` too,
   quoting those asks.

## raw_text

The **shortest verbatim phrase from the job description that supports the skill**, copied
exactly. Not a summary, not a synthesized phrase, not the whole bullet when a fragment
carries it. `raw_text` has to appear in the JD — the extractor rejects a mention whose
`raw_text` it cannot find, and so should a reviewer.

Where a bullet names several skills, each one gets the fragment that names it, not the
shared bullet.

## One criterion per skill per JD

A skill id appears **at most once** in a Golden. If the JD asks for it in more than one
place, the mentions collapse into one criterion:

- **Any `required` mention wins.** A skill named once in an optional section and once as a
  requirement is `required`.
- **`raw_text` quotes the mention that determined the label** — the `required` one where
  they disagree. Where the skill's bare name appears in several mentions, quote enough of
  the determining one to identify it.

## alternative_group: skills offered in place of each other

Added 2026-11-11 (HIR-251, Chandler's yes). When the posting accepts **any one of several
skills** for one ask, each of them gets the same `alternative_group` number — 1 for the
first such set in the posting, 2 for the next. Every other criterion has no
`alternative_group`.

- **Markers:** "at least one of", "one or more of", "X, Y or Z", "X and/or Y", and examples
  offered for a single ask ("a language such as X, Y or Z", "a framework like X or Y"). The
  posting wants the ask, and any one example meets it.
- **A slash between two skills of the same kind** ("Terraform/CloudFormation",
  "PyTorch/TensorFlow") offers either one: both are labeled and share a group. Added
  2026-11-21 (HIR-390). Chandler: "“Terraform/CloudFormation” is an either/or pair, so the
  two should share a group." A slash that does not join two skills of the same kind is not
  a pair: "CI/CD" is one skill, "Power BI/DAX" is a tool and its formula language.
- **Each member keeps its own criterion and label.** A group changes no `requirement`:
  every member is labeled by the rules above.
- **"or other", "or similar", "or comparable" add nothing** — no extra skill, no broad
  parent.
- **Not alternatives:** skills asked for together ("X and Y", "X, Y and Z"), and a broad
  skill named alongside its examples. "cloud platforms (GCP, AWS or Azure)" groups `gcp`,
  `aws` and `azure`; `cloud` stays out of the group.
- **An example is never required by itself** (HIR-507, 2026-12-06). Example markers:
  "e.g.", "such as", "like", "for example", "including but not limited to", German "wie",
  "z. B.", "beispielsweise", "etwa", and a list ending "or similar", "or comparable",
  "o. Ä." or "oder vergleichbar". Parentheses alone are not a marker: "causal inference
  (A/B testing, power analysis)" lists what is asked.
  - Every option the posting names counts toward the set, on the skill list or not.
    "AI coding agents (e.g., Claude Code, OpenCode, or similar)" offers two tools; only
    Claude Code has an id, but OpenCode is still a real option.
  - When only one option has an id — one example named ("platforms such as MLflow",
    "LangChain oder einer vergleichbaren Bibliothek"), or the others are not on the skill
    list ("n8n or Workato") — that skill is `nice_to_have`, whatever the heading says. The
    broad skill the ask names, if any, keeps the ask's label: "business intelligence tools
    (Looker, Tableau, Hex, or similar)" is `business-intelligence` required and `tableau`
    nice-to-have (golden_149).
  - Two or more options with ids form a group as above and keep the ask's label.
  - A skill also asked for on its own elsewhere keeps that ask's label.
- **A group needs at least two skills.** A skill also asked for on its own elsewhere in the
  posting (including as an unmarked tech-stack entry) is a requirement on its own: it leaves
  the group.
- A Golden whose groups have been checked carries `groups_reviewed: true`. Only those
  Goldens are scored on grouping; the others are not scored on it at all.

This matches extraction rule 9 in `PRINCIPLES` (`app/extract.py`).


## Seniority

One label per posting: `intern`, `junior`, `mid`, `senior`, or none.

- **Basis `stated`**: the title or text names the level.
  - **`intern`**: internships (`Praktikum`, `Pflichtpraktikum`, `intern`, `internship`,
    `Praktikant`) and student jobs (`Werkstudent`, `Werkstudentin`, `working student`,
    `workingstudent`). `intern` is **only ever `stated`** (from the title or an explicit
    internship/Werkstudent line), never `inferred` from years of experience.
    - *Example (Praktikum)*: `"Pflichtpraktikum Machine Learning / KI-Entwicklung (m/w/d)"`
      → `seniority: "intern"`, `seniority_basis: "stated"`,
      `seniority_signal: "Pflichtpraktikum Machine Learning / KI-Entwicklung (m/w/d)"`.
    - *Example (Werkstudent)*: `"AI Engineering - Workingstudent"` (or
      `"Werkstudent AI Engineering (m/w/d)"`) → `seniority: "intern"`,
      `seniority_basis: "stated"`, `seniority_signal: "AI Engineering - Workingstudent"`
      (e.g. `golden_002`).
  - **`junior`**: graduate, entry-level, trainee programmes, and `"(Junior)"` stay `junior`
    (not `intern`).
  - **`senior`**: lead, principal, staff, head, architect → `senior`.
- **Basis `inferred`**: read only from years of experience, "proven experience", or lead
  or mentoring duty (never used for `intern`). A range ("X–Y years") is read at its midpoint (decision of 2026-12-27,
  HIR-634, matching `app/seniority.py` / HIR-537): under 3 years or "first experience" →
  `junior`; 3 to under 5 years or "proven experience" → `mid`; 5 or more years, or
  lead/mentoring duty → `senior`. A range spanning 0 or 1 to 10+ years, or qualified as
  "depending on seniority level", welcomes every level → none (`null`). An open-ended
  count ("N+ years", "N or more years", "at least N years", "mindestens N Jahre") is read
  at N: 0–2 is junior, 3 or 4 mid, 5 and above senior (HIR-243). Words like experienced, expert,
  advanced, autonomous, production experience, and ownership language are not level signals
  on their own, and the depth of the qualifications is not a basis: a posting whose only
  level-ish phrase is one of those is none, not a guess.
- **None**: no usable signal. "All levels" is none, not mid. Do not default to mid.
- `seniority_signal` quotes the phrase the label rests on; required when stated.


## German

One label per posting: `required`, `nice_to_have`, or none (`null`). Only German counts;
English, "multiple languages" and other languages are none.

- `required`: German is asked for and not marked optional. A level ("C1", "B2+") alone is
  a requirement. An unmarked entry in a requirements list is required (same as skills).
- `nice_to_have`: marked optional — plus, preferred, beneficial, advantage, "not a hard
  requirement".
- **Basis `stated`** quotes the phrase in `german_signal`; it is the only basis. The
  language the posting is written in is never evidence (HIR-535): a posting written in
  German that asks for no language, or only for English, is none. Do not infer from the
  company's country or office location either.


## Degree

One label per posting, or none (`null`) when no degree is mentioned.

- `degree` is the **lowest** level named: `bachelor`, `master`, `phd` — the least a
  candidate must hold to get in. "Bachelor's or Master's" → `bachelor`; "MS or PhD" →
  `master`; "Master's degree (or above)" → `master`. "Degree in …", "university degree",
  "completed studies" with no level → `bachelor`. When the whole mention is optional
  ("ein Master oder Ph.D. ist von Vorteil"), the level is still the lowest named, with
  `nice_to_have`. A higher level the posting also welcomes is not recorded: one label per
  posting (decision of 2026-11-19, HIR-245).
- **German education wording** (`HIR-354`, approved 2026-12-15): record a degree only when
  a degree word is present (`Studium`, `Hochschulabschluss`, `Bachelor`, `Master`,
  `Diplom`). `"Bildungsweg"`, `"Ausbildung"`, or `"Qualifikation"` on its own records no
  degree (`null`).
- **Current enrolment is not a completed degree requirement** (decision of 2026-12-26,
  HIR-571): when the role itself accepts a current student — "currently studying",
  "enrolled in", "currently pursuing", including "currently studying or recently completed
  a degree" — it is `null` (`degree: null`, `degree_requirement: null`,
  `degree_or_equivalent: false`, `degree_signal: null`). A redirect telling students to
  apply to a different role does not make a completed-degree ask `null`.
- `degree_requirement` follows the skill rule: `nice_to_have` when marked optional or
  preferred (`preferred`, `preferably`, `ideally`, `plus`, `bonus`, `advantage`, Dutch
  `bij voorkeur`, German `von Vorteil`, `wünschenswert`, `idealerweise`); otherwise
  `required`, including a bare mention in a requirements list. Most postings are bare
  mentions, so most labeled degrees are `required` — that is correct, not a default to
  fix.
- `degree_or_equivalent` is true when the posting accepts work experience or a non-degree
  qualification in place of the degree: "or equivalent experience", "or comparable
  qualification/experience", "oder vergleichbare Qualifikation". "…or a related field",
  "or a comparable technical focus", "or comparable", and German "oder vergleichbar" /
  "oder vergleichbare Fachrichtung" following a list of study fields widen the *field of
  study*, not work experience in place of a degree → `false`.
- `degree_signal` quotes the phrase, including the "or equivalent" wording when present.
- `attrs_reviewed: false` marks pre-filled German/degree labels not yet checked by a person.


## Production

One label per posting: `required`, `nice_to_have`, or none (`null`).

- `required`: the candidate is asked to build, ship, operate, deploy, or run software that
  real users depend on, and the ask is not marked optional. Past record, present ability,
  and stated expectation count equally (decision of 2026-12-27, HIR-572):
  - **Building alone is enough** (`"you have built production data pipelines"` is
    `required` with no shipping or operating clause beside it), and a hyphenated modifier
    on the object does not weaken it (`production-grade`, `production-ready`,
    `production-oriented` software/systems are production software).
  - `"you've shipped … into production"` / `"you have shipped X to production"`
  - `"you've shipped analytics or models into production, not just notebooks"`
    (`"in production, not just notebooks"` as part of a requirement, never a responsibility)
  - German `"im produktiven Einsatz"` in a requirements list (including past work such as
    `"Prompts… im produktiven Einsatz verbessert"`)
- `nice_to_have`: the same demand marked optional — explicit markers (`plus`, `preferred`,
  `ideally`, `advantage`, `bonus`) or soft phrasing (`relevant`, `welcome`, `helpful`,
  `appreciated`, `of interest`).
- `null`:
  - Responsibilities or duties only (`"you will deploy models to production"`,
    `"von der Idee bis zum produktiven Einsatz"`, `"sichere, skalierbare Systeme bereitstellen"`).
  - Building a product without production wording (`"hands-on building the product… Python, RAG, and agentic workflows"`).
  - A code-quality bar alone (`"write production-grade code"`).
  - Knowledge *about* production alone (`"familiar with MLOps"`).
  - A demand scoped to one seniority level in a posting open to several levels (e.g. a
    senior-only bullet in an "all levels" posting, as in `golden_006`).
- `production_basis` is `stated` whenever a value is set; `production_signal` quotes the phrase.


## Career track: not labeled

A posting's career track (AI Engineer, ML Engineer, Data Scientist, ML Platform, Research,
Forward Deployed Engineer, Data Engineer) is decided from its title by a fixed rule, never
by a labeler or the model, so a Golden carries none. Label a posting's skills the same way
whatever its track.

For the record of where the tracks end (HIR-408): a forward deployed engineer builds and
deploys AI systems embedded with a customer, and the title says so ("forward deployed" or
"forward deployment" with "engineer", or "FDE"). Solutions engineers, solutions
architects, customer engineers and implementation engineers are **not** forward deployed
engineers; they are the adjacent, often sales-leaning roles, and are collected only when
their title names AI or ML work like any other title. A title with the FDE words that also
names another track ("Forward Deployed AI Engineer") is Forward Deployed Engineer.

For Data Engineer (HIR-399): titles naming `data engineer`, `analytics engineer`, `ETL` /
`data pipeline engineer`, `data platform engineer`, or German `Dateningenieur` (including
`(m/w/d)` variants) go to `data-engineer`, excluding `data analyst`, `data scientist`
(stays `data-scientist`), `BI analyst`, and sales roles. Boundary with ML Platform:
pipelines and platforms for models (`MLOps`, `ML Platform`, `ML Infra`) stay `ml-platform`;
pipelines and platforms for data (`Data Platform Engineer`, `Data Pipeline Engineer`,
`ETL Engineer`, `Data Engineer`) go to `data-engineer`. Forward Deployed titles and
explicit AI/ML role titles (`Machine Learning Engineer`, `AI Engineer`) keep their own
track when paired with data engineering.

## Settling a disagreement: the five adjudication rules

Added 2026-11-30 (HIR-87). When two labelers disagree on a skill, these five rules settle
it, in this order. They were applied through the whole HIR-70 review queue and given to the
judge model word for word. **They sit under this guide, not beside it:** where a rule and a
section above disagree, the section above wins.

1. A qualification bullet or sentence that names a skill counts, even if the phrase is
   broad.
2. A title or years-of-experience line does not: "experience *as* a software engineer" is a
   seniority signal, not a skill; "experience *with* ML systems" is a skill.
3. An API being consumed is not `apis`; calling a model's API is the `llms` criterion.
   `apis` means building or designing APIs.
4. Any required mention wins; `raw_text` quotes the determining mention.
5. Responsibilities do not count unless the candidate is also asked for the skill, and a
   broad or parent skill the text does not name is not added.

The worked case (golden_037): the judge dropped six labels that sat in a "Current Tech
Stack" list rather than a qualification bullet, on rules 1 and 4. The guide's tech-stack
rule (rule 4 under "requirement") reaches a stack entry, so five of them stayed. Only `llms`
was dropped, on other grounds: its quote "GenAI" came from "You are passionate about the
potential of GenAI", which is neither a stack entry nor a skill demand.

## Verifying a label: the human spot-check

**This section changes no labeling rule.** It records how a label is *checked* and by whom,
not what a label means, so it invalidates no stored eval. Every rule above is unchanged.

A label's provenance says who read it:

- `labeled_by` — the models that produced it. Agreement between them is not correctness.
- `adjudicated` — the fields a person decided (a disagreement, a judge split, a flag).
- `spot_checked_by_human` — labels a person read in a spot-check and confirmed.
- `spot_checked` / `spot_checked_by` (whole-Golden) — a **model** answered these. They are
  not human verification and the sampler ignores them.

### The protocol

`scripts/spot_check.py sample` then `apply`. The properties that make the number mean
something:

1. **Label level, not posting level.** One skill or one attribute per item, so the sample
   size is the number of labels read, not postings opened.
2. **Seeded and stratified**, drawn before the reviewer sees anything, with attributes given
   their own share so they are not swamped by skills.
3. **The pool excludes every label a person has already read** — `adjudicated`,
   `spot_checked_by_human`, and attributes under a true `seniority_reviewed` /
   `attrs_reviewed`. Re-asking a settled question measures nothing.
4. **Blind.** No labeler outputs, no third-labeler read, no earlier adjudication notes. A
   reviewer shown three models agreeing is no longer an independent read.
5. **Each item is pre-answered and decidable in under 30 seconds.** Both checks — is this
   asked of the candidate; is it `required` or `nice_to_have` — are stated with a one-line
   reason, plus a "watch for" line naming the likeliest misreading. The reviewer confirms or
   flips. Quote-verbatim is not a human question: the auto-check enforces it, and the bold
   span in the shown context is the located quote.
6. **A null attribute shows its evidence of absence** — every mention of that attribute's
   trigger words in the posting (German/Deutsch/Sprache; degree/Abschluss/Studium;
   years/Senior/Lead/Junior), or the explicit statement that there are none.
7. **German postings are shown in English, translated.** The quoted phrase stays bold in the
   translation, the LABEL line carries the German verbatim, the section heading is translated
   and classified, and an optional marker is named by its English meaning *and* by which
   bullet it attaches to — the most common way these labels go wrong.
8. **`apply` never changes a label's value.** A label called wrong goes to
   `corrections_to_decide` and is ruled on separately, so scoring and relabeling stay apart.

**Decision rule:** 0–1 errors in 30 accepts the batch; record the rate and the Wilson 95%
interval. 2 or more means a second sample of 30 and a written note on what the models miss
together.

### Figures

| batch | read by | result |
|---|---|---|
| HIR-70 held-out, 22 Goldens (golden_025–047) | a person, 2026-11-02, 30 labels seed 0 | **0 errors of 30**, Wilson 95% [0.000, 0.114] — skills 0/24, attributes 0/6 |
| same batch, earlier 15-label check | `claude-fable-5-1` | 0 errors of 15, Wilson 95% [0.000, 0.204] — a model, not human verification |

Read the interval, not the rate: 30 labels do not rule out an 11% error rate. It is still the
first bound on this answer key that does not rest on models agreeing with each other.

Two readings were put up as candidate rule changes and came back **confirmed as-is**, so the
rules above stand unedited: "These are meant to be indicative, not hard requirements" above a
list does not flip the section to `nice_to_have` (golden_038), and "MS or PhD" takes the
highest level named (golden_040). The second was later reversed: on 2026-11-19 (HIR-245)
the degree rule became the lowest level named, and golden_040 moved to `master`.
