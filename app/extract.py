"""Stage 2: job-description text → skill mentions, as taxonomy ids.

Does: build the prompt (general principles + the taxonomy as a lookup list), call the
model once asking for a single tool call, and turn the tool output into validated mentions.
Labels the taxonomy doesn't know become `proposed` items, never mentions.

Does NOT: read images (that's stage 1), retry failed calls, write to the database,
add or change taxonomy entries, or contain rules about specific job descriptions.
Policy belongs in taxonomy/skills.json; the prompt stays general (AGENTS.md).

Invariants:
  - Seniority is one of intern/junior/mid/senior with a basis, or absent; never a guess
    without a basis, a "stated" level always carries its quoted signal, and "intern" is only
    ever "stated" (never inferred).
  - German, degree and production experience follow the same rule: a value needs its quoted
    signal from the text. The posting's own language is never a signal (HIR-535: German
    once had an "inferred" case for postings written in German; it is gone). Anything
    inconsistent collapses to "not mentioned", never to a guess.
  - Every returned mention has a skill_id that exists in the taxonomy it was run with.
  - Each skill_id appears at most once per job; if any mention is required, it is required.
  - Alternative groups (HIR-251) are numbered 1..n per job and have at least two members;
    a skill asked for on its own as well as in a group is kept on its own. A group whose
    other options are all off the skill list leaves its one listed member nice-to-have,
    never required by itself (HIR-507).
  - Every mention's raw_text is found in the job text (whitespace/case-insensitive);
    unsupported items are reported in `rejected`, not silently kept.
  - A call that does not produce exactly one record_skills tool call raises
    ExtractionError. tool_choice is "auto" (forced tool use is rejected by current
    models), so the prompt asks for the call and `strict` keeps its arguments valid.
  - A tool call that carries nothing at all — no skills, nothing proposed, nothing
    rejected, and none of the four attributes — raises EmptyExtractionError (HIR-172). A
    well-formed empty call is a failed read, not a posting without skills: the caller
    leaves the job unstamped and counts it as failed, instead of storing a blank job that
    looks processed, and drops the posting if a second read is blank too (Chandler's
    decision of 5 Nov). Zero skills *with* any attribute found stays a success.
  - A job board's short summary that asks the candidate for nothing (`is_summary`, decided
    in code) stores every skill as nice-to-have with no alternative group, whether the
    ordinary reading found it (HIR-993) or, when the reading found no skill, a second
    question asked which skills the work names (HIR-920). The second call only keeps a
    skill when the quote writes its name. The first request is the same for every posting,
    so nothing else is read differently. If the second call fails, the whole reading fails
    and the job stays unstamped.
"""

import hashlib
import os
import re
from dataclasses import dataclass, field, replace

from app.grounding import UNGROUNDED_REASON
from app.taxonomy import Taxonomy

# The live reader is Claude Haiku 5.5 (HIR-409): on the 60 sealed postings it scored at
# least as well as Sonnet 5.5 at about an eighth of the cost per posting (HIR-383). To go
# back, set HIRING_RADAR_MODEL=claude-sonnet-5-5 (it fits the 4096 cap below as well).
DEFAULT_MODEL = os.environ.get("HIRING_RADAR_MODEL", "claude-haiku-5-5")
# Haiku writes longer answers than Sonnet and a reading cut off at the cap returns nothing,
# so it was measured at 8192 (HIR-223, HIR-368) and runs live at 8192.
MAX_TOKENS = 8192
# A reading cut off at MAX_TOKENS is tried once more with this much room (9 Dec: postings
# with very long requirement lists were cut off on every run and stayed "not read yet").
LONG_MAX_TOKENS = 16384
NEW_PREFIX = "new:"
# What the model is sent, beyond the prompt. Part of extractor_version, so changing how the
# input is built re-extracts every job, the same as a prompt or taxonomy change.
INPUT_FORMAT = "title-on-top"

PRINCIPLES = """\
You extract the technical skills a job description asks candidates to have.

1. Only extract skills the candidate is asked to have: from requirements, qualifications,
   "nice to have" lists, or a dedicated tech-stack section. Ignore technologies that appear
   only in responsibilities or the company description unless the candidate is also asked
   for them.
2. A skill is a programming language, framework, library, tool, platform, technique, or
   technical practice. Spoken languages, degrees, years of experience, industry or domain
   knowledge, and soft skills are not skills. Academic fields listed inside a degree
   requirement ("Master's or PhD in machine learning, computer science, statistics, or related
   fields") are part of the degree, not standalone skills — report a skill only when the
   posting asks for it outside the degree clause. By contrast, technical skills named inside
   a years-of-experience requirement ("4+ years of software engineering, machine learning, or
   applied AI experience", "7+ years of data science experience") are still skills — report
   each skill named there. The year count itself and job titles ("3+ years as a software
   engineer") remain excluded.
3. Map each skill to an id from the taxonomy below. Use the id the text actually supports.
   If the text names both a broad skill and specific ones, include each. Do not add a broad
   skill the text does not ask for.
   Report a skill only when the text names it: its name, a usual spelling or abbreviation,
   a translation, or a phrase that clearly means that skill. A word spelled like a skill
   that means something else in the posting ("pipeline" in a sales pipeline, "model" in a
   business model) does not name it, and neither does an abbreviation that stands for
   something else in the posting's field. A bare "orchestration" or "workflow orchestration"
   in an infrastructure or data-pipeline list ("Distributed systems, model serving,
   orchestration") is not llm-orchestration unless the context is LLM or agent orchestration.
4. Concrete technologies given as examples ("e.g.", "such as", in parentheses) count as
   skills in their own right. Rule 9 says how required each one is.
5. If no taxonomy entry fits, use "new:<Label>" with a short, conventional name for the skill.
6. requirement is "nice_to_have" only when the wording marks it optional (preferred, plus,
   bonus, nice to have, ideally, is an advantage). Otherwise "required". A section heading
   that marks its section optional sets the default for every item under it, until the next
   heading; a marker on the item itself overrides that default either way.
   A skill asked for only in a heading, line or clause scoped to a more senior level than
   the lowest level the posting invites ("Senior level:", "for senior candidates", "at
   senior level you also bring") is "nice_to_have": a candidate at the lower level can be
   hired without it. If the skill is also asked for without that scope, that ask decides
   its label.
   A tool named only in a section describing the company's own tools or stack ("Our stack",
   "Tech stack", "We work with", "Our tools") is "nice_to_have": it says what the company
   runs, not what the candidate must bring. The same holds for a tool named only where the
   company's opening describes what it runs. If the tool is also asked for elsewhere, that
   ask decides its label. The stack section's own explicit words still decide ("you'll
   need", "must" make it "required"), and a stack line inside a requirements list
   ("Experience with our stack: X, Y") is a requirement like any other.
   Wanting a skill is not having it: wording that asks only for appetite toward the skill
   ("eager to", "eagerness to", "interest in", "interested in", "keen to", "curious about",
   "excited by", "hungry to", "willing to learn", "ready to learn", "readiness to learn",
   German "Interesse an", "Lust auf") makes that skill
   "nice_to_have" whatever the heading says. So does wording that accepts appetite in
   place of experience — "experience with X, or a strong interest in X", "knowledge of X
   or the readiness to learn it" — since the candidate can qualify without X.
   Three limits. The appetite has to govern the skill itself: where one sentence asks the
   candidate to have one skill and only wants another, the first is "required" and the
   second is "nice_to_have". A clause about deepening, growing in, or continuing to learn a
   skill the sentence already asks for does not soften it: that skill stays "required".
   And the employer's own enthusiasm about candidates or applications is not the candidate's
   appetite toward a skill, so it changes no label.
   When a label rests on appetite wording, raw_text must include the appetite phrase, not
   just the bare skill name.
7. raw_text is the exact phrase from the job description that supports the skill, copied
   verbatim.
8. Report each skill id at most once. Report every skill you find.
9. alternative_group: when the posting accepts any one of several skills in place of each
   other, give each of them the same alternative_group number — 1 for the first such set
   in the posting, 2 for the next. Markers: "at least one of", "one or more of",
   "X, Y or Z", "X and/or Y", and examples offered for a single ask ("a language such as
   X, Y, or Z", "a framework like X or Y"): the posting wants the ask, and any one example
   meets it. A slash between two skills of the same kind ("Terraform/CloudFormation",
   "PyTorch/TensorFlow") also offers either one, so both share a group; a slash that does
   not join two skills of the same kind is not a pair ("CI/CD" is one skill, "Power BI/DAX"
   is a tool and its formula language). Every member takes the requirement of the ask as a
   whole, by rule 6.
   Grouping never removes a skill: report every skill rules 3 and 4 call for, then mark
   the groups. A broad skill named with its examples ("B such as X, Y or Z") is still
   reported, with alternative_group null; only X, Y and Z share a group. "or other",
   "or similar" and "or comparable" add no skill of their own, but every skill the text
   does name is still reported. Skills asked for together ("X and Y", "X, Y and Z") are
   not alternatives: null. A set needs at least two skills; any skill not in one is null.
   Example markers include "e.g.", "such as", "like", "for example", "including but not
   limited to", German "wie", "z. B.", "beispielsweise", "etwa", and a list ending "or
   similar", "or comparable", "o. Ä." or "oder vergleichbar". An example is never
   required by itself: the posting can be met without it.
   - Every option the posting names keeps the set's number, including one that needs
     "new:<Label>" because it is not in the taxonomy. "AI coding agents (e.g., Claude
     Code, OpenCode, or similar)" is claude-code and new:OpenCode, both in one set.
   - When only one option has a taxonomy id — the ask names a single example ("a
     gateway such as LiteLLM", "cloud data warehouses (like Snowflake)", "X or a
     comparable library"), or the other options all need "new:" — that skill is
     "nice_to_have", whatever the heading says. The broad skill the ask names, if any,
     keeps the ask's label.
   - A skill the posting also asks for on its own elsewhere keeps that ask's label.
   - Separate tracks are sets too. A posting that hires into several tracks or roles, of
     which the candidate joins one, asks for a track's skills only of those who pick that
     track. Example: "Junior Engineer (TypeScript / Python / DevOps / AI / Data)", whose
     text then lists the skills of each track (TypeScript, Node and React for one; Python,
     ML and LLMs for another; SQL and data pipelines for a third), and asks the candidate
     to choose one. Each track's skills form one set: 1 for the first track, 2 for the
     next. A skill the posting asks of every track (in a part common to all, or under each
     track) is in no set and keeps its own label. A skill named under several tracks but
     not all goes in the set of the first track that names it. A track that names only one
     skill leaves that skill "nice_to_have": the candidate can qualify through another
     track. Several roles in a title are a hint, not the signal: the text must offer them
     as separate tracks ("choose one", "one of our tracks", "you'll join one of these
     teams", "either ... or"). A title that lists the stack of one role ("Backend Engineer
     (Python / AWS)") is not tracks.

Also report the seniority the posting targets:
- "intern", "junior", "mid", or "senior". Internships (Praktikum, Pflichtpraktikum, intern,
  internship) and student jobs (Werkstudent, working student, workingstudent) are intern.
  Graduate, entry-level, trainee programmes, and "(Junior)" stay junior. Lead, principal,
  staff, head, and architect are senior.
- seniority_basis is "stated" when the title or text names the level outright. "intern" is
  only ever "stated" (from the title or an explicit internship/Werkstudent line), never
  "inferred" from years of experience. Otherwise "inferred", and only from: years of
  experience (under 3 junior, 3 to under 5 mid, 5 or more senior; read a range at its
  midpoint), "proven experience" (mid), or lead or mentoring responsibility (senior). Words
  like experienced, expert, advanced, autonomous, or production experience are not level
  signals on their own.
- A posting open to several levels ("all levels", or separate requirements per level) has
  no single level: null. If the posting gives no usable signal, set seniority to null and
  basis to null.
- seniority_signal is the verbatim phrase you based it on, or null.

Also report whether the posting asks for German:
- german is "required" when German is asked for and not marked optional, "nice_to_have"
  when it is marked optional (plus, preferred, ideally, advantage), or null when the
  posting does not ask for German at all. English or other languages do not count.
- The language the posting is written in is never evidence: a posting written in German
  that asks for no language, or only for English, is null.
- german_basis is "stated" when german has a value, otherwise null.
- german_signal is the verbatim phrase that asks for German, or null.

Also report the degree the posting asks for:
- degree is the lowest level named: "bachelor", "master", or "phd" — the least a
  candidate must hold to get in. "Bachelor's or Master's" is "bachelor"; "MS or PhD" is
  "master"; "Master's degree (or above)" is "master". An unspecified "degree in computer
  science" is "bachelor". When the whole mention is optional ("a Master's or PhD is an
  advantage"), the level is still the lowest named, with "nice_to_have". A higher level
  the posting also welcomes is not recorded. null when no degree is mentioned.
- Current enrolment is not a completed degree requirement: when the role itself accepts
  a current student ("currently studying", "enrolled in", "currently pursuing", including
  "currently studying or recently completed a degree"), yield degree null,
  degree_requirement null, degree_or_equivalent false, and degree_signal null. A redirect
  telling students to apply to a different role does not make a completed-degree ask null.
- degree_requirement is "nice_to_have" when marked optional or preferred ("preferred",
  "preferably", "ideally", "plus", "bonus", "advantage", Dutch "bij voorkeur", German
  "von Vorteil", "wünschenswert", "idealerweise"); otherwise "required", including a bare
  mention in a requirements list. null when degree is null.
- degree_or_equivalent is true only when the posting accepts work experience or a
  non-degree qualification in place of the degree ("or equivalent experience", "or
  comparable qualification", "oder vergleichbare Qualifikation"). It is false when "or a
  related field", "or comparable", "oder vergleichbar", or "oder vergleichbare
  Fachrichtung" follows a list of study fields (e.g. "Studium in Informatik, Statistik,
  Finance oder vergleichbar" widens the field of study, not experience in place of a
  degree). false otherwise, and false when degree is null.
- degree_signal is the verbatim phrase naming the degree (include the "or equivalent"
  wording if present), or null.

Also report whether the posting demands production work of the candidate:
- The question is whether the candidate is asked to build, ship, operate, deploy or run
  software that real users depend on. Test the verb against its object: one of
  build / ship / operate / deploy / run, applied to production systems, services,
  applications, pipelines or workflows, is "required". **The verb carries the demand, not the tense**:
  a past record ("you have shipped X to production", "you've shipped analytics or models
  into production, not just notebooks"), a present ability ("able to take a service to
  production") and a stated expectation count equally.
  **Building alone is enough** — "you have built production data pipelines" is "required"
  with no shipping or operating clause beside it — and a hyphenated modifier on the
  object does not weaken it: production-grade, production-ready and production-oriented
  software is production software. Markers for "required": that demand is made of the candidate and not marked
  optional — "track record of building and running production systems", "experience
  building and operating production systems", "commercial experience in production
  environments". In German: "Du hast bereits Produkte in den produktiven Betrieb
  gebracht", "Erfahrung mit produktiven Anwendungen", and "im produktiven Einsatz" in a
  requirements list (including past work such as "Prompts… im produktiven Einsatz
  verbessert").
- "nice_to_have" when that same demand is marked optional. The marker may be explicit
  (plus, preferred, ideally, advantage, bonus) or soft phrasing that frames the demand as
  welcome rather than expected (relevant, welcome, helpful, appreciated, of interest).
- null when the posting does not ask the candidate for it. Work the job involves is not an
  ask: "you will deploy models to production", "take prototypes to production", "from idea
  to production", "von der Idee bis zum produktiven Einsatz" are responsibilities, null —
  the same rule as for technologies that appear only in responsibilities.
- A bar on the code itself, with no demand to build, ship or run it, is null:
  "write production-grade code", "strong Python skills, including writing
  production-quality code and tests". The verb decides, not the modifier — build, ship,
  operate, deploy or run production software is "required"; write, or code to, a
  production standard is null. One posting often carries both a clause apart; label the
  demanding clause, ignore the quality clause.
- What the candidate knows *about* production — MLOps, deployment, monitoring — is a
  knowledge bar, not a demand to have done it: "familiar with MLOps practice and how
  models are served once live" is null. Asking what someone knows of production is not
  asking what they have built or run.
- Explicit production wording is required: "production", "production-grade/ready/oriented",
  "in den produktiven Einsatz", "produktive Systeme", "Produktivsetzung", or explicit live
  operations / full-lifecycle deployment. Never infer production from building products
  without production wording ("building software products"), scale or reliability phrasing
  ("applications at scale", "high throughput/reliability"), internal platforms for other
  teams, generic web-service maintenance, a bare topic list ("expertise in ... deployment"),
  or German "produktiver Einsatz" meaning productive daily use of a tool (such as coding
  assistants) rather than running software in a production environment.
- A demand scoped to one seniority level in a posting open to several levels is null: a
  bullet prefixed with a level heading, in a posting whose title or requirements invite
  more than one level, is not a job-wide demand, because the track open to a junior does
  not carry it. A demand that every candidate the posting invites must meet is "required".
- production_basis is "stated" whenever a value is set; there is nothing to infer.
- production_signal is the verbatim phrase, or null when not mentioned.

Always respond by calling the record_skills tool exactly once. Do not reply with text.

10. A broad skill is asked for whenever its name is written in an ask, in any form: as a
    noun, as a modifier of another word ("B platforms", "B libraries", "B infrastructure",
    "B workloads", "B-based", "B-powered"), inside a hyphenated or compound word, as its
    adjective, abbreviated, or in another language. When an ask names a broad skill and then
    gives examples of it, report the broad skill first, then each example: they are separate
    skills (rules 3 and 4). Before you finish, reread each ask for a broad term you have not
    reported. This adds nothing the text does not write: a list of specific skills alone
    never implies the broad skill they belong to.
10a. Three skill boundaries override broad-word matches (rule 10) and loose taxonomy aliases:
    - `ai-ml`: requires classic machine learning or AI and ML named together ("AI/ML", "KI/ML",
      "AI and machine learning", "Applied AI"). Never report `ai-ml` for bare "AI", "KI",
      "Artificial Intelligence", "Künstliche Intelligenz", or modifiers like "AI-powered",
      "AI-enabled", "AI-based", "AI-driven", "AI systems", "KI-Anwendungen", or "KI-Frameworks".
      Standalone "Machine Learning" (or "maschinelles Lernen") is `machine-learning` alone, not
      `ai-ml`; LLM or GenAI work is `llms`, not `ai-ml`.
    - `apis`: means building, designing, developing, or deploying APIs or web services. Never
      report `apis` for consuming, calling, ingesting from, or integrating external, third-party,
      enterprise, or model APIs ("API integrations", "API-based integrations", "working with APIs",
      or using REST APIs/JSON/webhooks to connect tools); calling an LLM API is `llms`, not `apis`.
    - `ai-developer-tooling`: requires explicit coding, software-development, or coding-agent scope;
      bare "AI tools", "AI-assisted tools", "AI-assisted workflows", or "KI-Tools" do not qualify.
10b. Do not drop `software-engineering` or `ai-deployment` when an ask names them alongside years
    of experience, other skills, or a production requirement:
    - `software-engineering`: report it whenever an ask explicitly names "software engineering",
      "software development", "Softwareentwicklung", or "building production/substantial software
      (systems)" — including inside years-of-experience lines ("5+ years of software engineering",
      "3+ years of backend software engineering", "6 years in software or data engineering",
      "3 Jahre Erfahrung in der Software- oder KI-Entwicklung"), in coordinated compounds
      (extract every discipline in "software or data engineering" or "Fullstack- oder
      Softwareentwicklung"), in hyphenated forms ("Software-Engineering-Kenntnisse"), or paired
      with a language or sub-skills ("software engineering skills in Python"). Still exclude
      bare "coding", "programming", "engineering foundation", "software-related projects",
      "software solutions", generic "basic workflows", and job titles ("as a software engineer").
    - `ai-deployment`: report it when an ask explicitly names deploying, deployment, productizing,
      shipping to production, or integrating models into production for AI, ML, LLM, VLM, or
      agent systems ("deploying LLM/ML systems", "deployed and operated LLMs", "shipped GenAI
      into production", "deployment" in an LLMOps/MLOps ask, and German "in den produktiven
      Einsatz gebracht", "produktive Bereitstellung", "Produktivsetzung"). Setting `production`
      or extracting `llms`, `agents`, `machine-learning`, `mlops`, or `inference-optimization`
      does not replace `ai-deployment`. Keep it strictly to explicit deployment/shipping asks —
      do NOT report `ai-deployment` for generic "building/implementing/operating production AI/ML
      systems" without a deploy/ship/productize verb, nor for responsibilities or plain data/web
      workloads.
11. For seniority, years of experience count however they are written: in digits, in words,
    or in another language ("several years" and its translations are years of experience).
    Read a range ("X–Y years") at its midpoint: under 3 is junior, 3 to under 5 is mid,
    5 or more is senior. A range from 0 or 1 to 10 or more years ("0 to 10+ years"), or
    one whose sentence says it depends on the seniority level, welcomes every level and
    decides nothing (null). An open-ended count ("X or more years", "X+ years") is read at
    X (under 3 junior, 3 to under 5 mid, 5 or more senior).
"""
# Rules 10 and 11 are HIR-368's round-3 trial (evals/experiments/trials/hir-368-round-3.md),
# placed where the trial placed them, after the closing line (HIR-383/HIR-409). HIR-634
# (option 1) amended rule 11 to read years ranges at their midpoint to match app/seniority.py.
# HIR-1336 added skill-boundary rules 10a and 10b right after rule 10 while keeping rule 11
# at the very end of PRINCIPLES so seniority recency stays intact.

# --- the second question for a short summary (HIR-920) -------------------------------

# JobLeads and similar boards cut a posting to about 300-520 characters; the next shortest
# real posting in the 15 Dec check was 750. Counted with the job title on top.
SUMMARY_MAX_CHARS = 700

# Wording that asks the candidate for something, in English, German and Dutch. One hit and
# the text is not a summary in this sense. Wide on purpose: a miss leaves a job as it is
# today, a false catch would mark an asked-for skill nice-to-have.
_ASK_WORDS = r"""
requir\w* | requisite\w* | prerequisite\w* | need | needs | needed | must | mandatory
| years | yrs? | yoe | \d+\+?\s*-?\s*year
| experienced?\s+(?:in|with|of|across|using|as|on|building|working|developing|designing|deploying|managing|leading)
| (?:have|has|having|with|bring\w*|prior|previous|proven|strong|solid|hands-on|relevant|work|industry|professional|practical|of|and)\s+(?:[\w/+\#.,&-]+\s+){0,4}experience
| proficien\w* | qualif\w* | you\s+(?:already\s+)?(?:have|bring|possess|know|are|hold) | you['’](?:ve|re)
| you(?:['’]ll|\s+will)\s+(?:have|bring) | expertise | experts?\s+in | skills? | skilled | background
| knowledge\s+(?:of|in|about) | knowledgeable | familiar\w* | fluen\w*
| degrees? | bachelor\w* | master['’]?s | b\.?sc | m\.?sc | ph\.?\s?d\w* | ideal\w* | candidates? | applicants?
| prefer\w* | an?\s+(?:(?:big|strong|huge|definite)\s+)?(?:plus|bonus|advantage|asset) | nice[\s-]to[\s-]have | desir\w*
| calls?\s+for | demands? | comfort | should | ability | able\s+to | capab\w+\s+of | understanding\s+of | comfortable | track\s+record
| demonstrated | mastery | well[\s-]versed | adept | competen\w*
| (?:looking\s+for|seek\w*)\s+(?:someone|people|engineers|developers) | (?:who|that)\s+(?:has|have|can|is|are|knows?)
| eager\w* | interest(?:ed)?\s+in | keen | curious | willing\w* | passion\w* | expect\w*
| voraussetz\w* | vorausgesetzt | erforder\w* | benötig\w* | brauch\w* | anforderung\w* | kenntnis\w* | \w+kenntnisse\w*
| erfahr\w* | \w+erfahrung\w* | jahre?n? | abschluss\w* | studium | studien\w* | ausbildung\w* | (?:du|sie)\s+(?:hast|haben|bist|sind|bring\w*|kannst|können|verfüg\w*|beherrsch\w*)
| bringst | mitbring\w* | mit\s+bring\w* | fließend\w* | verhandlungssicher\w* | sicher\w*\s+umgang | verfüg\w* | beherrsch\w*
| ideal\w* | idealerweise | wünschenswert | von\s+vorteil | qualifikation\w* | profil | fähigkeit\w* | vertraut\w*
| solltest | sollten | musst | müssen | muss | interesse\s+an | lust\s+auf | versiert\w* | fundiert\w*
| vereis\w* | eisen | ervar\w* | werkervaring | kennis | jaar | opleiding\w* | diploma\w* | beheers\w*
| (?:je|jij|u)\s+(?:hebt|heeft|bent|beschikt|kunt|kan|brengt) | beschik\w* | vaardig\w* | moet | moeten | nodig
| een\s+(?:pré|plus) | kandida\w* | vloeiend\w* | achtergrond | bekend\s+met | affiniteit
"""
_ASK = re.compile(
    r"(?<!\w)(?:" + re.sub(r"\n\|?\s*|\s+\|\s+", "|", _ASK_WORDS.strip()) + r")(?!\w)", re.I
)
# The same words where they are the object of the work, not of the candidate: "translate
# business requirements", "as needed". Taken out before looking for an ask.
_NOT_AN_ASK = re.compile(
    r"\b(?:business|user|customer|client|product|data|operational|regulatory|contract|evolving)"
    r"\s+(?:needs|requirements)\b|\bas\s+needed\b",
    re.I,
)
_BULLET = re.compile(r"^\s*(?:[•▪●·*–-]|\d+[.)])\s+\S", re.M)

SUMMARY_RULE = """\
This text is a job board's short summary of a posting, and it asks the candidate for
nothing. For this text only, rule 1 is replaced: report the skills its description of the
work names, the ones the person hired will use or work on.

- requirement is "nice_to_have" for every one of them, and alternative_group is null.
- raw_text must contain the skill's name as the text writes it.
- Report a skill only when the text names that skill itself. A bare "AI", the employer's
  product, its industry, a team's or department's name, and an everyday word that happens to
  be spelled like a skill ("go", "make", or "testing" and "monitoring" as part of ordinary
  duties) are not skills.
- Nothing from the job title alone, and nothing from a description of the company.
- If the work names no skill, return an empty list.
- The other fields: null, or false for degree_or_equivalent.
"""

UNNAMED_REASON = "the quote does not name the skill"

SENIORITY_LEVELS = ("intern", "junior", "mid", "senior")
REQUIREMENT_LEVELS = ("required", "nice_to_have")
DEGREE_LEVELS = ("bachelor", "master", "phd")

TOOL = {
    "name": "record_skills",
    "description": "Record the technical skills the job description asks candidates to have.",
    "strict": True,  # arguments validate against the schema; replaces forced tool_choice
    "input_schema": {
        "type": "object",
        "properties": {
            "skills": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "skill_id": {
                            "type": "string",
                            "description": "A taxonomy id, or new:<Label>.",
                        },
                        "requirement": {"type": "string", "enum": ["required", "nice_to_have"]},
                        "raw_text": {"type": "string"},
                        "alternative_group": {
                            "anyOf": [{"type": "integer"}, {"type": "null"}],
                            "description": "Same number = any one of these meets the ask; null otherwise.",
                        },
                    },
                    "required": ["skill_id", "requirement", "raw_text", "alternative_group"],
                    "additionalProperties": False,
                },
            },
            # A nullable enum must be anyOf: the API rejects an enum whose values do not all
            # match a union `type` (400 "Enum value 'junior' does not match declared type").
            "seniority": {
                "anyOf": [{"type": "string", "enum": list(SENIORITY_LEVELS)}, {"type": "null"}],
                "description": (
                    "intern (internships, Praktikum, Werkstudent, working student), "
                    "junior (incl. graduate, entry-level, trainee), mid, senior, or null."
                ),
            },
            "seniority_basis": {
                "anyOf": [{"type": "string", "enum": ["stated", "inferred"]}, {"type": "null"}],
                "description": (
                    "'stated' when named outright (always required for intern), "
                    "'inferred' from years/mentoring, or null."
                ),
            },
            "seniority_signal": {"type": ["string", "null"]},
            "german": {
                "anyOf": [{"type": "string", "enum": list(REQUIREMENT_LEVELS)}, {"type": "null"}]
            },
            "german_basis": {"anyOf": [{"type": "string", "enum": ["stated"]}, {"type": "null"}]},
            "german_signal": {"type": ["string", "null"]},
            "degree": {
                "anyOf": [{"type": "string", "enum": list(DEGREE_LEVELS)}, {"type": "null"}]
            },
            "degree_requirement": {
                "anyOf": [{"type": "string", "enum": list(REQUIREMENT_LEVELS)}, {"type": "null"}]
            },
            "degree_or_equivalent": {"type": "boolean"},
            "degree_signal": {"type": ["string", "null"]},
            "production": {
                "anyOf": [{"type": "string", "enum": list(REQUIREMENT_LEVELS)}, {"type": "null"}]
            },
            "production_basis": {
                "anyOf": [{"type": "string", "enum": ["stated"]}, {"type": "null"}]
            },
            "production_signal": {"type": ["string", "null"]},
        },
        "required": [
            "skills",
            "seniority",
            "seniority_basis",
            "seniority_signal",
            "german",
            "german_basis",
            "german_signal",
            "degree",
            "degree_requirement",
            "degree_or_equivalent",
            "degree_signal",
            "production",
            "production_basis",
            "production_signal",
        ],
        "additionalProperties": False,
    },
}


class ExtractionError(RuntimeError):
    pass


class CutOffError(ExtractionError):
    """The answer hit the output cap before it finished. Worth one try with more room."""


class EmptyExtractionError(ExtractionError):
    """The call completed but carried nothing at all — a failed read, not a blank posting.

    Its own type because the caller treats it differently from a transport or schema
    failure: a posting that reads blank twice is dropped (HIR-172), while a connection
    error can be retried for ever.
    """


@dataclass(frozen=True)
class Mention:
    skill_id: str
    requirement: str
    raw_text: str
    # Same number on two or more mentions of one job = alternatives: any one meets the
    # requirement (HIR-251). None = the skill stands alone.
    alternative_group: int | None = None


@dataclass(frozen=True)
class Proposed:
    label: str
    requirement: str
    raw_text: str


@dataclass(frozen=True)
class Seniority:
    level: str | None  # intern | junior | mid | senior | None
    basis: str | None  # stated | inferred | None (intern is only ever stated)
    signal: str | None  # verbatim phrase, or None


NO_SENIORITY = Seniority(None, None, None)


@dataclass(frozen=True)
class German:
    requirement: str | None  # required | nice_to_have | None (not mentioned)
    basis: str | None  # stated | None ('inferred' only on rows read before HIR-535)
    signal: str | None  # verbatim phrase when stated, else None


NO_GERMAN = German(None, None, None)


@dataclass(frozen=True)
class Degree:
    level: str | None  # bachelor | master | phd | None (not mentioned)
    requirement: str | None  # required | nice_to_have | None
    or_equivalent: bool  # posting accepts equivalent experience instead
    signal: str | None  # verbatim phrase; always present when level is set


NO_DEGREE = Degree(None, None, False, None)


@dataclass(frozen=True)
class Production:
    """A demand to ship or operate software real users depend on (HIR-69)."""

    requirement: str | None  # required | nice_to_have | None (not asked for)
    basis: str | None  # 'stated' or None: there is no inferred case
    signal: str | None  # verbatim phrase; always present when requirement is set


NO_PRODUCTION = Production(None, None, None)


@dataclass
class Extraction:
    seniority: Seniority = NO_SENIORITY
    german: German = NO_GERMAN
    degree: Degree = NO_DEGREE
    production: Production = NO_PRODUCTION
    mentions: list[Mention] = field(default_factory=list)
    proposed: list[Proposed] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    extractor_version: str = ""
    taxonomy_version: int = 0
    usage: dict = field(default_factory=dict)
    # The model's tool call exactly as it arrived, before any validation dropped or rewrote an
    # item, and the model that produced it. Kept so a reading can be re-parsed years later by
    # something better than today's parser (HIR-170); nothing in the pipeline reads them.
    # None on an Extraction built by hand rather than from a model call (the seed and legacy
    # import scripts), which is how the log tells a real reading from a backfilled row.
    raw_output: dict | None = None
    model: str = ""


# --- pure parts -------------------------------------------------------------------


def taxonomy_block(tax: Taxonomy) -> str:
    lines = [f"TAXONOMY (version {tax.version}) — id: Display [aliases]"]
    for s in sorted(tax.skills.values(), key=lambda s: s.id):
        alias = f" [{', '.join(s.aliases)}]" if s.aliases else ""
        lines.append(f"{s.id}: {s.display}{alias}")
    return "\n".join(lines)


def system_prompt(tax: Taxonomy) -> str:
    return PRINCIPLES + "\n\n" + taxonomy_block(tax)


# Bump by 1 whenever any answer-checking or tidy-up rule changes what is stored for the
# same model answer (HIR-309): parse_skills, _stronger, _settle_groups, parse_seniority,
# parse_german, parse_degree, parse_production, _quoted, the in-text grounding check,
# `new:` handling, or Taxonomy.resolve / CASE_SENSITIVE in app/taxonomy.py.
# Starts at 0 and is only hashed when non-zero so the stamp stays byte-identical until the
# first rule change (zero re-reads today). app/seniority.py stays outside RULES_VERSION
# (Chandler's 4 Dec decision, decisions/2026-12-04-hir-537-seniority-rule-after-the-reader.md:
# post-read seniority rules are re-applied via the repair workflow, not a model re-read).
RULES_VERSION = 0


def extractor_version(tax: Taxonomy, model: str, summary_read: bool = True) -> str:
    """Changes whenever the prompt, tool schema, taxonomy, model, the second question for
    a short summary, or the answer-checking / tidy-up rules (`RULES_VERSION`) change.
    `summary_read=False` is the stamp of the same extractor before that question existed,
    which is how app/targeted_reread.py knows that only blank summaries can read
    differently (HIR-920)."""
    parts = system_prompt(tax) + repr(TOOL) + model + INPUT_FORMAT
    if summary_read:
        parts += SUMMARY_RULE + _ASK.pattern + _NOT_AN_ASK.pattern + _BULLET.pattern
        parts += str(SUMMARY_MAX_CHARS)
    if RULES_VERSION:
        parts += f"rules{RULES_VERSION}"
    return f"x2-{hashlib.sha256(parts.encode()).hexdigest()[:10]}"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def extraction_input(title: str | None, text: str) -> str:
    """The text the model sees: the job title on top, then the posting.

    Feed sources keep the title in its own column, so without this the model never sees
    "Senior …" or "Werkstudent …", the main stated-seniority signal. Text that already opens
    with the title (screenshots, pasted postings) is left as is."""
    t = (title or "").strip()
    if not t or _norm(t) in _norm(text[:300]):
        return text
    return f"{t}\n\n{text}"


def is_summary(text: str) -> bool:
    """Is this (the text the model sees, title on top) a short summary that asks the
    candidate for nothing? Short, running prose, and no wording of an ask anywhere."""
    if len(text.strip()) > SUMMARY_MAX_CHARS or _BULLET.search(text):
        return False
    return not _ASK.search(_NOT_AN_ASK.sub(" ", text))


def wants_summary_read(reading, text: str) -> bool:
    """Does this first reading (an Extraction, or the exception it ended in) call for the
    second question? Only a summary whose reading worked and found no skill."""
    blank = isinstance(reading, EmptyExtractionError) or (
        isinstance(reading, Extraction) and not reading.mentions
    )
    return blank and is_summary(text)


def _names(skill, quote: str) -> bool:
    """Does the quote write one of the skill's names (singular or plural), as a word of its own?"""
    # Kept local so app/extract.py adds no top-level definitions outside merge_reviewed.py.
    non_plural_endings = ("ss", "us", "as", "ops", "js", "ies", "ses", "ics")
    non_plural_words = frozenset(
        {"adls", "analysis", "jenkins", "kubernetes", "postgres", "rails", "redis"}
    )
    no_add_s_words = frozenset({"make"})

    def name_variants(name: str) -> set[str]:
        norm = _norm(name)
        if not norm:
            return set()
        out = {norm}
        words = norm.split()
        last = words[-1]
        if last.isalpha() and len(last) >= 3:
            if (
                last.endswith("s")
                and len(last) >= 4
                and not last.endswith(non_plural_endings)
                and last not in non_plural_words
            ):
                out.add(" ".join([*words[:-1], last[:-1]]))
            elif not last.endswith("s") and norm not in no_add_s_words:
                out.add(" ".join([*words[:-1], f"{last}s"]))
        return out

    names = {skill.id, skill.id.replace("-", " "), skill.display, *skill.aliases}
    variants = {v for n in names for v in name_variants(n)}
    quote = _norm(quote)
    return any(re.search(rf"(?<!\w){re.escape(v)}(?!\w)", quote) for v in variants)


def parse_skills(
    items: list, tax: Taxonomy, jd_text: str
) -> tuple[list[Mention], list[Proposed], list[dict]]:
    jd = _norm(jd_text)
    by_id: dict[str, Mention] = {}
    proposed: dict[str, Proposed] = {}
    rejected: list[dict] = []
    # Groups that had a real option the skill list does not know (HIR-507): "Claude Code,
    # OpenCode, or similar" stays a choice even though only Claude Code has an id.
    off_list: set[int] = set()

    for item in items:
        if not isinstance(item, dict):
            rejected.append({"item": item, "reason": "not an object"})
            continue
        sid = str(item.get("skill_id", "")).strip()
        req = item.get("requirement")
        raw = str(item.get("raw_text", "")).strip()
        if req not in ("required", "nice_to_have"):
            rejected.append({"item": item, "reason": "bad requirement"})
            continue
        if not raw or _norm(raw) not in jd:
            rejected.append({"item": item, "reason": UNGROUNDED_REASON})
            continue

        group = item.get("alternative_group")
        group = (
            group if isinstance(group, int) and not isinstance(group, bool) and group >= 1 else None
        )
        if sid.lower().startswith(NEW_PREFIX):
            label = sid[len(NEW_PREFIX) :].strip()
            known = tax.resolve(label)
            if known is None:
                key = label.lower()
                if key and (key not in proposed or req == "required"):
                    proposed[key] = Proposed(label, req, raw)
                if key and group is not None:
                    off_list.add(group)
                continue
            sid = known
        elif sid not in tax.skills:
            known = tax.resolve(sid)  # model sometimes emits the display name
            if known is None:
                rejected.append({"item": item, "reason": "unknown skill_id"})
                if group is not None:
                    off_list.add(group)
                continue
            sid = known

        prev = by_id.get(sid)
        if prev is None or _stronger(req, group, prev):
            by_id[sid] = Mention(sid, req, raw, group)

    mentions = sorted(_settle_groups(by_id.values(), off_list), key=lambda m: m.skill_id)
    return mentions, sorted(proposed.values(), key=lambda p: p.label.lower()), rejected


def _stronger(req: str, group: int | None, prev: Mention) -> bool:
    """Does a second mention of the same skill outrank the one kept? Required beats
    nice-to-have; at the same level, asked for on its own beats being one of a group,
    since a standalone ask is a requirement by itself (DECISIONS 2026-11-11)."""
    if req != prev.requirement:
        return req == "required"
    return group is None and prev.alternative_group is not None


def _settle_groups(mentions, off_list: set[int] = frozenset()) -> list[Mention]:
    """Renumber groups 1..n in order of the model's numbers, and drop the number from a
    group left with one member (its partners were rejected, unknown, or kept standalone):
    an alternative to nothing is a plain mention.

    Except when the partners it lost were real options the skill list does not know
    (`off_list`, HIR-507): the posting still accepts any one of them, so the one on the
    list is not required by itself. It is kept as nice-to-have, the same label the prompt
    gives a lone example ("a gateway such as LiteLLM")."""
    mentions = list(mentions)
    sizes: dict[int, int] = {}
    for m in mentions:
        if m.alternative_group is not None:
            sizes[m.alternative_group] = sizes.get(m.alternative_group, 0) + 1
    renumber = {g: i for i, g in enumerate(sorted(g for g, n in sizes.items() if n > 1), start=1)}
    out = []
    for m in mentions:
        g = m.alternative_group
        lone_option = g is not None and sizes.get(g) == 1 and g in off_list
        req = "nice_to_have" if lone_option else m.requirement
        out.append(Mention(m.skill_id, req, m.raw_text, renumber.get(g)))
    return out


def parse_seniority(data: dict, jd_text: str) -> Seniority:
    """Validate the model's seniority fields; anything inconsistent collapses to NO_SENIORITY.

    A level needs a basis; a signal must be quoted from the text (else it is dropped, the
    level is kept); "stated" requires a signal, since a stated level is by definition visible;
    "intern" is only ever "stated", never inferred from years of experience (HIR-241).
    """
    level = data.get("seniority")
    basis = data.get("seniority_basis")
    if isinstance(level, str):
        level = level.strip(" \"'") or None
    if isinstance(basis, str):
        basis = basis.strip(" \"'") or None
    if level not in SENIORITY_LEVELS or basis not in ("stated", "inferred"):
        return NO_SENIORITY
    if level == "intern" and basis != "stated":
        return NO_SENIORITY
    signal = _quoted(data.get("seniority_signal"), jd_text)
    if basis == "stated" and signal is None:
        return NO_SENIORITY
    return Seniority(level, basis, signal)


def _quoted(signal, jd_text: str) -> str | None:
    """The signal if it is a non-empty string found in the text, else None.

    Normalizes typographic apostrophes/quotes to ASCII and strips markdown bold markers (`**`)
    during comparison, while leaving single `*` and `_` intact (HIR-1144).
    """
    if not isinstance(signal, str):
        return None
    signal = signal.strip()
    if not signal:
        return None
    # Map curly/modifier apostrophes and curly double quotes to ASCII before matching.
    quote_trans = str.maketrans("\u2019\u2018\u02bc\u00b4\u201c\u201d", "''''\"\"")

    def _quote_norm(s: str) -> str:
        return _norm(s.translate(quote_trans).replace("**", ""))

    norm_signal = _quote_norm(signal)
    if not norm_signal or not any(ch.isalnum() for ch in norm_signal):
        return None
    return signal if norm_signal in _quote_norm(jd_text) else None


def parse_german(data: dict, jd_text: str, rejected: list | None = None) -> German:
    """Validate the German fields. A value needs basis "stated" and a quoted signal.
    "inferred" (the posting is written in German) is no longer evidence (HIR-535), so it
    collapses to NO_GERMAN like anything else without a quote."""
    req = data.get("german")
    basis = data.get("german_basis")
    if isinstance(req, str):
        req = req.strip(" \"'") or None
    if isinstance(basis, str):
        basis = basis.strip(" \"'") or None
    if req not in REQUIREMENT_LEVELS or basis != "stated":
        return NO_GERMAN
    signal = _quoted(data.get("german_signal"), jd_text)
    if signal:
        return German(req, basis, signal)
    if req == "required" and rejected is not None:
        raw = data.get("german_signal")
        raw_signal = raw.strip() or None if isinstance(raw, str) else None
        rejected.append(
            {
                "item": {
                    "field": "german",
                    "value": req,
                    "basis": basis,
                    "raw_text": raw_signal,
                },
                "reason": "german_quote_not_found",
            }
        )
    return NO_GERMAN


def parse_degree(data: dict, jd_text: str, rejected: list | None = None) -> Degree:
    """Validate the degree fields. A degree is always stated, so a level without a quoted
    signal is dropped. or_equivalent is only kept alongside a level."""
    level = data.get("degree")
    req = data.get("degree_requirement")
    if isinstance(level, str):
        level = level.strip(" \"'") or None
    if isinstance(req, str):
        req = req.strip(" \"'") or None
    if level not in DEGREE_LEVELS or req not in REQUIREMENT_LEVELS:
        return NO_DEGREE
    signal = _quoted(data.get("degree_signal"), jd_text)
    if not signal:
        if req == "required" and rejected is not None:
            raw = data.get("degree_signal")
            raw_signal = raw.strip() or None if isinstance(raw, str) else None
            rejected.append(
                {
                    "item": {
                        "field": "degree",
                        "value": level,
                        "requirement": req,
                        "raw_text": raw_signal,
                    },
                    "reason": "degree_quote_not_found",
                }
            )
        return NO_DEGREE
    return Degree(level, req, bool(data.get("degree_or_equivalent")), signal)


def parse_production(data: dict, jd_text: str) -> Production:
    """Validate the production-experience fields. The demand is always visible in the text,
    so a requirement without a quoted signal is dropped; there is no inferred basis."""
    req = data.get("production")
    basis = data.get("production_basis")
    if isinstance(req, str):
        req = req.strip(" \"'") or None
    if isinstance(basis, str):
        basis = basis.strip(" \"'") or None
    if req not in REQUIREMENT_LEVELS or basis != "stated":
        return NO_PRODUCTION
    signal = _quoted(data.get("production_signal"), jd_text)
    return Production(req, "stated", signal) if signal else NO_PRODUCTION


def parse_summary_skills(
    items: list, tax: Taxonomy, jd_text: str
) -> tuple[list[Mention], list[Proposed], list[dict]]:
    """The second question's answer: every skill nice-to-have and on its own, whatever the
    model said, and only where the quote names the skill (regardless of item order)."""

    def resolve_sid(raw_sid: str) -> str | None:
        if raw_sid.lower().startswith(NEW_PREFIX):
            return tax.resolve(raw_sid[len(NEW_PREFIX) :].strip())
        if raw_sid in tax.skills:
            return raw_sid
        return tax.resolve(raw_sid)

    items = [
        {**i, "requirement": "nice_to_have", "alternative_group": None}
        if isinstance(i, dict)
        else i
        for i in items
    ]
    named_first: list = []
    unnamed_items: list[tuple[str, dict]] = []
    for i in items:
        if isinstance(i, dict):
            raw_sid = str(i.get("skill_id", "")).strip()
            sid = resolve_sid(raw_sid)
            if sid is not None and not _names(tax.skills[sid], str(i.get("raw_text", "")).strip()):
                unnamed_items.append((sid, i))
                continue
        named_first.append(i)
    mentions, proposed, rejected = parse_skills(named_first, tax, jd_text)
    accepted_ids = {m.skill_id for m in mentions}
    rejected_unnamed: set[str] = set()
    for sid, i in unnamed_items:
        m2, _, r2 = parse_skills([i], tax, jd_text)
        if not m2:
            rejected.extend(r2)
        elif sid not in accepted_ids and sid not in rejected_unnamed:
            rejected_unnamed.add(sid)
            rejected.append({"item": i, "reason": UNNAMED_REASON})
    return mentions, proposed, rejected


def build_request(tax: Taxonomy, jd_text: str, model: str, max_tokens: int = MAX_TOKENS) -> dict:
    return {
        "model": model,
        "max_tokens": max_tokens,
        "system": [
            {"type": "text", "text": system_prompt(tax), "cache_control": {"type": "ephemeral"}}
        ],
        "tools": [TOOL],
        "tool_choice": {"type": "auto"},
        "messages": [
            {"role": "user", "content": f"<job_description>\n{jd_text}\n</job_description>"}
        ],
    }


def build_summary_request(tax: Taxonomy, jd_text: str, model: str) -> dict:
    """The normal request plus SUMMARY_RULE, after the cached prompt so the cache still hits."""
    request = build_request(tax, jd_text, model)
    request["system"] = [*request["system"], {"type": "text", "text": SUMMARY_RULE}]
    return request


# --- I/O wrapper ------------------------------------------------------------------


def make_client():
    import anthropic  # imported here so tests never need credentials

    return anthropic.Anthropic()


def _tool_input(response) -> dict:
    """The one record_skills call's arguments, or the ExtractionError that says why not."""
    if response.stop_reason == "max_tokens":
        raise CutOffError("call did not complete: stop_reason='max_tokens'")
    if response.stop_reason == "refusal":
        raise ExtractionError(f"call did not complete: stop_reason={response.stop_reason!r}")
    blocks = [
        b
        for b in response.content
        if getattr(b, "type", None) == "tool_use" and b.name == TOOL["name"]
    ]
    if len(blocks) != 1:
        raise ExtractionError(f"expected one {TOOL['name']} call, got {len(blocks)}")
    if not isinstance(blocks[0].input.get("skills"), list):
        raise ExtractionError("tool input has no 'skills' list")
    return blocks[0].input


def _usage(response) -> dict:
    usage = getattr(response, "usage", None)
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    )
    return {k: getattr(usage, k, None) for k in keys} if usage else {}


def extraction_from_message(response, tax: Taxonomy, jd_text: str, model: str) -> Extraction:
    """Turn one model response into a validated Extraction. `response` is a `Message`,
    whichever call produced it: `client.messages.create`'s return value, or one item's
    `result.message` from the Batch API (app/pipeline.py, HIR-222) — both carry the same
    shape, so a batched reading is validated exactly like a direct one."""
    data = _tool_input(response)
    mentions, proposed, rejected = parse_skills(data["skills"], tax, jd_text)
    if is_summary(jd_text):
        mentions = [Mention(m.skill_id, "nice_to_have", m.raw_text, None) for m in mentions]
    attr_rejected: list[dict] = []
    seniority = parse_seniority(data, jd_text)
    german = parse_german(data, jd_text, rejected=attr_rejected)
    degree = parse_degree(data, jd_text, rejected=attr_rejected)
    production = parse_production(data, jd_text)
    if not (mentions or proposed or rejected) and (
        (seniority, german, degree, production)
        == (NO_SENIORITY, NO_GERMAN, NO_DEGREE, NO_PRODUCTION)
    ):
        raise EmptyExtractionError(
            "tool call carried nothing: no skills and no seniority/german/degree/production"
        )

    return Extraction(
        seniority=seniority,
        german=german,
        degree=degree,
        production=production,
        mentions=mentions,
        proposed=proposed,
        rejected=[*rejected, *attr_rejected],
        extractor_version=extractor_version(tax, model),
        taxonomy_version=tax.version,
        usage=_usage(response),
        raw_output=dict(data),
        model=model,
    )


def extract(
    jd_text: str,
    tax: Taxonomy,
    client,
    model: str = DEFAULT_MODEL,
    max_tokens: int = MAX_TOKENS,
) -> Extraction:
    """One reading: the normal call, and for a short summary that came back without skills
    the second question (HIR-920)."""
    try:
        reading = _first_reading(jd_text, tax, client, model, max_tokens)
    except EmptyExtractionError as e:
        reading = e
    return finish_reading(reading, jd_text, tax, client, model)


def finish_reading(reading, jd_text: str, tax: Taxonomy, client, model: str) -> Extraction:
    """The reading itself, or for a blank summary the reading plus the skills its work names.
    `reading` is an Extraction or the EmptyExtractionError the first call ended in, which is
    raised again when the second question finds nothing either (HIR-172's two-tries rule)."""
    if wants_summary_read(reading, jd_text):
        response = client.messages.create(**build_summary_request(tax, jd_text, model))
        data = _tool_input(response)
        mentions, proposed, rejected = parse_summary_skills(data["skills"], tax, jd_text)
        first = reading
        if isinstance(first, EmptyExtractionError):
            if not mentions and not proposed:
                raise first
            first = Extraction(
                extractor_version=extractor_version(tax, model),
                taxonomy_version=tax.version,
                raw_output={},
                model=model,
            )
        second = _usage(response)
        listed = {p.label.lower() for p in first.proposed}
        return replace(
            first,
            mentions=mentions,
            proposed=first.proposed + [p for p in proposed if p.label.lower() not in listed],
            rejected=first.rejected + rejected,
            usage={
                k: (first.usage.get(k) or 0) + (second.get(k) or 0)
                for k in {**first.usage, **second}
            },
            # Both answers as they arrived: the log keeps what each call returned.
            raw_output={**(first.raw_output or {}), "summary_read": dict(data)},
        )
    if isinstance(reading, EmptyExtractionError):
        raise reading
    return reading


def _first_reading(jd_text: str, tax: Taxonomy, client, model: str, max_tokens: int) -> Extraction:
    """An answer cut off at the normal cap is asked for once more with LONG_MAX_TOKENS;
    `max_tokens=LONG_MAX_TOKENS` goes straight to the long call."""
    try:
        response = client.messages.create(**build_request(tax, jd_text, model, max_tokens))
        return extraction_from_message(response, tax, jd_text, model)
    except CutOffError:
        if max_tokens >= LONG_MAX_TOKENS:
            raise
    response = client.messages.create(**build_request(tax, jd_text, model, LONG_MAX_TOKENS))
    return extraction_from_message(response, tax, jd_text, model)
