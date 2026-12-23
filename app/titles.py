"""Tidy a scraped job title before it is stored (HIR-540).

Does: take the title a feed or a page handed us and remove what is not the job title:
invisible characters and doubled spaces; learn4good's damage ("Junior) Machine Learning
Engineer; m/w/d" becomes "(Junior) Machine Learning Engineer (m/w/d)"); an aggregator's
"arbeitnow <Company>" wedge; a leading "#15056"; and trailing pieces after "·", "|", " - ",
"–" or "—" (or in a closing bracket) that are only a place, a work mode, a salary, a board's
own words ("View role", "Jobs at", "6 hours ago"), a requisition id (even one glued to a work
mode, "HybridJob ID: 5566") or the stored employer's own name ("- CADFEM Germany GmbH"). A
trailing ", <place>" goes when it names a place ("AI/ML Engineer, Berlin"), and so does a
closing "at <Company> <City>, <State>" (HIR-592). A salary anywhere in
the title ends it: "AI Engineer Adobe $120.7k - $228.6k/year - San Jose" keeps
"AI Engineer Adobe". An unclosed "(" at the end is closed. HIR-702 adds: a slogan after a
separator (three or more words opening like a sentence: "| Build AI That Ships", "— Power
the Future of Travel", "| jij bouwt …"); a board's count of openings ("| 5 vacatures"); a
contract length ("6+ Months", "ASAP"); a leading "<the stored employer>:"; a stray "*" (right after a letter only when it closes the title and is the only one, HIR-1225);
and a last "; Clinical AI" that learn4good wrote for "(Clinical AI)". HIR-720 adds: a board's
own label in front ('Cleaned original title: "…"', with the gender marker that board made
up); a scrape row with a "time ago" ("… Epic Games London, … a day ago" keeps what comes
before the stored employer, "CO Coinflow … 4 months ago Machine Learning Engineer" what comes
after the time); TikTok's "<City> Regular R&D" before its job id; a German board's category
list ("- Anwendungsentwicklung, Ingenieur"); a recruiter or job board named after a dash
("- Selby Jennings", "- Jobbird.com"); the Dutch "Word " ("become") in front; "Full Time",
"Preferred" and "only local to …" tails; a city left glued in front of ", <country>"; and a
title written in capitals, which gets ordinary capitals (acronyms such as AI, ML and LLM
stay, the gender marker goes to lower case). HIR-742 adds: a pay figure in euros written
"35,00 €/Std."; a place glued in front of the gender marker ("… Frankfurt am Main (m/w/d)")
or after it ("(m/w/d),Burghausen", "(m/w/d)Berlin - …", "(m/w/d) Bochum oder remote"); a
German start date ("ab März 2027") and a closing "→"; the board's "Vacature in <city>:" and
"Hiring - " in front (HIR-775: and "<Company> is hiring:"); a requisition number in front ("R-10068105 ", "741/B - "); a badge in
square brackets ("[updated]"); a closing "NEW" in capitals; who may apply ("local to NY",
"No CPT/OPTs", "10+ Years exp."); a time zone ("(Pacific Time)"); a working-week pattern
("4×9 Werken"); "::" and a hyphen glued to the word before it ("Chicago, IL- ONSITE 2X
Week") as separators; a slogan after ":" ("Spatial AI Engineer: From Vision Breakthroughs to
Product"); a leading "Remote" / "On-Site" / "Hybrid" in front of a level or a role word
("Remote Backend Engineer"); learn4good's "A; B; C" for "A (B) - C"; and "Ai" for "AI".
HIR-770 adds: a work mode in the middle of a title ("— Hybrid (3 days) –", "— Onsite 4+ Days
|") or at either end of a comma list after a separator ("– Hybrid, Enterprise AI"), with a
perk next to it ("Equity"); "Role" and "Work" after a work mode ("– Flexible Work"); " // " as
a separator; a German contract length ("12+ Monate"); a start month alone ("- Januar"); a
security clearance asked for ("- DV Required", "— TS/SCI Cleared"); and a board's code after
a bracketed work mode ("NYC (Hybrid) PTQ").
HIR-807 adds: a keyword list after the title ("- LLMs, Agentic AI, Python": three or more
items, all on the skill list or a "<kind> AI"); the stored employer with a generic ending
("- Realfy Solutions" for "Realfy"); and a repost board's row ("A <title> <Company> via
Greenhouse <Place> - <Category>"), read against the title its posting text opens with.
`stored_title` now places the posting with its links too, as ingest does.
HIR-821 adds sales tails after a separator or ":", only with a job noun in front: "Customer /
Enterprise / Production Impact"; "… Startup"; "End-to-End … Delivery"; "Deploy …"; a keyword
list ending in a field ("LLMs, RAG & Fintech") or opening with "Production" ("Production
GenAI, Data Pipelines"). A tail that names AI stays when the title in front does not (it
decides the job's family). Also: ". Job in Hamburg German Careers"; a closing "Remote" with
no separator ("Research Engineer Remote", "(fmd) Remote"); and LinkedIn's "· TypeScript /
Node.js · Berlin / Remote · Baugewerbe / Construction" (a code stack and a trade).
HIR-937 adds exact wordings only: the sales tails "Global Impact", "Mission Impact" and "Power
AI at Scale"; "LA, ML & Cloud"; "(Hiring for US Enterprise Customer)"; "Eligible for SC";
"(Remote / Mobil möglich)"; a leading "Remote" before "Enterprise AI"; a glued "--remote/…";
and the missing space in "AI Engineer -Microsoft AI tools".
HIR-998 adds: " : " as a separator, and a programming language after it (": Python"); four or
more skills each behind a "|", a programming language among them; "Vollzeit (40h)"; "Freelance"
and "Now Hiring"; "Hybrid Remote for EdTech AI"; "<investor>-Backed … Startup", which goes even
when it alone names AI, because it describes the employer; "- USDS" when the stored employer
carries that name; a leading "NSL- "; and the stored employer glued on without its closing
"Trading" ("AI Platform Engineer Group One"), right after a job noun and only for a name of two
or more words.
HIR-1129 adds: the slogans "Protect the/our/Next-Gen …", "Models to Deployment", ", End-to-End
Product Impact", "at Global Scale", and "Build AI That Scales" or "Agentic Ad-Tech Startup" with no
separator; "- Locals", "- Location OPEN", "(Sofort einstellen)", "- For German Resident Only"; a
skill list in brackets that ends in "& <skill>"; an employer's name cut off after "|" ("| Amp");
a place in front of a closing bracket (", UK (AI Connectivity)"), ", Hamburg location", and a
place or "Remote" glued to a ":" phrase; ", Remote"; request numbers "- SAID 26-18540" and "/ 1708"; and
"AI/ ML" for "AI/ML".
HIR-1225 adds: "Location : <place>" (what follows the place stays); "(PST Candidates Only)"; ", need locals only";
"With ROPES ASSESSMENT REQUIRED"; a closing "(dringend) gesucht"; one closing "*" that is the title's only
star; a garbled Windows apostrophe is put back; and every other control or unassigned character counts as a space, every format character goes.
HIR-990 adds, in `stored_title` only, for a posting with a SmartRecruiters job link: the page
headline's "| SmartRecruiters" and the employer in front, when that employer is the one the
link names ("SAP IT Business Systeme Senior AI Scientist … | SmartRecruiters"). HIR-1074:
trailing digits on the link's employer slug ("Ubisoft2", "SopraSteria1", "AECOM2") still match.
HIR-927: a slogan, a keyword list or a ":" phrase stays when it is the only part of the title
that names AI ("Software Engineer — Build AI That Ships"), as a sales tail does: the job's
family is read from the stored title.
HIR-894: `_strip_tail` refuses any cut that changes the job's career track (`family_of`,
except `_BACKED` from HIR-998); ":" and "Job in <place>" cuts stop at the next separator so
a trailing specialism ("- Computer Vision", "| Computer Vision") stays; and "Deploy Team"
(and similar team/org/tooling names) is not treated as a sales line.
HIR-648 adds: a leading "Need " and a glued "-NO C2C"; a leading "Remote-Friendly" and "Remote"
before "A/AI"; "(Remote Eligible)"; a work-mode and place tail with no separator after a job noun
("Remote (EU) or Hamburg office"); "Shoreditch" as a London place; "with Stock Options"; a
trailing "Est." / "OKX Est."; and strips a stray comma or dash left before a closing gender marker
when a place before it goes ("Senior AI Engineer, Berlin (m/w/d)").
HIR-929: a German or English hanging hyphen before a joining word ("Voll- oder Teilzeit",
"Remote- oder Hybrid", "Front- und Backend") is not read as a separator, and working-hours or
work-mode tails after "in" or a gender marker ("(m/w/d) in Voll- oder Teilzeit") go cleanly.
HIR-930: currency-less salary tails ("– 90K + equity", "- Up to 120k"), square-bracket badges
("[Remote]", "[Berlin]", leading "[Remote]"), "!" on board tags ("| Apply now!"), leading
"Remote" before Data/Research/KI, and emojis (stripped before leading work modes).
HIR-928: team and product names are not cut as slogans ("Help Center AI", "Help Desk Automation",
"Transform Language Models Team", "Our World in Data", "Empower Team, Machine Learning"), job
reference numbers require a whole word after id/no/number ("Job Notifications" and "Job
Normalization" stay), and a common domain word after "|" ("| Data" at Databricks) is not cut as
a truncated employer name.

`stored_title` is what ingest stores. It never changes where a job is placed: the place
rules read the title as well as the location (a title tying a remote job to the US keeps it
out of Remote (EU), HIR-455; a posting with no location line is placed by its title). When
dropping a place or work-mode piece would change what those rules read, that piece stays;
when even the salary or board words matter to them (pay in pounds, HIR-534), only the
invisible characters and spacing are tidied.

Does NOT: drop a piece it cannot name ("AI Engineer - NLP" keeps its subtitle), touch the
first piece of a title, drop a leading work mode in front of anything but a level or a
role word ("Hybrid Cloud Engineer" and "Remote Sensing Engineer" are real titles), split a company name off the end with no separator
("Machine Learning Engineer IMC Trading" stays, unless a salary or a "time ago" follows and
the name is the stored employer's, or it is the "Group One" case above), drop a comma subtitle that is not a place
("Research Scientist, Post-Training"), or call a model.

Invariants: pure; idempotent (cleaning a clean title changes nothing); never returns an
empty title for a non-empty one.
"""

import json
import re
import unicodedata
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

from app import employer, geo

_INVISIBLE = re.compile("[​‌‍⁠﻿­]")
# HIR-1129: a private-use character (a web page's icon font) stands where a space was: job
# 4477, "AI Engineer \ue089 Agentic Ad-Tech Startup".
_ODD_SPACE = re.compile("[    　\ue000-\uf8ff]")
# HIR-930: decorative emojis ("🚀 AI Engineer", "AI Engineer (f/m/d) 🚀").
_EMOJI = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u231A-\u231B\u23E9-\u23F3\u23F8-\u23FA"
    r"\u2B50\u2B55\uFE0F\u20E3]+"
)

# The gender marker German postings carry: m/w/d, w/m/d, m/f/d, m/f/x, d/f/m, …
# "div" and "gn" (geschlechtsneutral) are spellings learn4good passes on too (HIR-592).
_G = r"(?:div|[mwfdx])"
_GENDER = r"(?:" + _G + r"\s*/\s*" + _G + r"(?:\s*/\s*" + _G + r")?|all genders?|gn)"
# learn4good writes it after ";" and loses the "(" of a leading "(Junior)"; what follows the
# marker in that shape is the board's category list or a work mode, never the title.
_SEMI_GENDER = re.compile(r"\s*;\s*\(?(" + _GENDER + r")\)?(?![\w/])(.*)$", re.I)
_LOST_OPEN = re.compile(r"^([^()]{1,40})\)")
# A level in front whose ")" was lost: "(Senior/Junior AI Engineer" (HIR-702, job 669).
_LEVEL = r"(?:senior|junior|lead|staff|principal|mid|medior|sr\.?|jr\.?)"
_OPEN_LEVEL = re.compile(r"^\((" + _LEVEL + r"(?:\s*/\s*" + _LEVEL + r")*)\s+(?=\w)", re.I)


def _restore_lost_open(t: str) -> str:
    """Put back a "(" learn4good wrote as ";" before an unmatched ")" (HIR-702, jobs 291 and
    327): "AI Products; LLM & RAG)" is "AI Products (LLM & RAG)". With no ";" to turn back,
    a short leading "Junior)" gets its "(" in front (HIR-540)."""
    depth = 0
    for i, ch in enumerate(t):
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth:
                depth -= 1
                continue
            semi = t.rfind(";", 0, i)
            if semi != -1 and "(" not in t[semi:i] and ")" not in t[semi:i]:
                return _restore_lost_open(
                    t[:semi].rstrip() + " (" + t[semi + 1 : i].strip() + t[i:]
                )
            return _LOST_OPEN.sub(r"(\1)", t)
    return t


_ARBEITNOW = re.compile(r"\s+arbeitnow\b.*$", re.I)
_LEADING_NUMBER = re.compile(r"^#\d+\s+")
# A requisition id, and everything after it. The board's label row can glue a work mode to it
# ("HybridJob ID: 5566", HIR-592): that mode goes with the id. HIR-928: require a whole word
# after id/no/number so "Job Notifications" and "Job Normalization" stay.
_JOB_ID = re.compile(
    r"\s*[-|·,]?\s*(?:\b(?:remote|hybrid|on-?site)(?=(?:job|req|ref))|\b)"
    r"(?:job|req(?:uisition)?|ref(?:erence)?)\s*(?:(?:id|no|number)\b\.?|#)\s*[:#]?\s*\S+.*$",
    re.I,
)
_TRAILING_ID = re.compile(r"\s+#?[A-Z]{0,4}-?\d{5,}$")
# A link label the page scraper kept ("; opens tab", "(opens in a new window)", HIR-580).
_OPENS_TAB = re.compile(
    r"\s*[;,|·-]?\s*\(?opens\s+(?:in\s+)?(?:a\s+)?(?:new\s+)?(?:tab|window)\b.*$", re.I
)
# The whole title in one pair of quotes, with no quote inside (HIR-580).
_QUOTED = re.compile(r'^["“„]([^"“”„]+)["”“]$')

# A "c", "ca." or "Est." before the figure means "about" and goes with it ("c£95K", HIR-702).
# HIR-930: also a 2- or 3-digit "k" salary without a currency sign ("– 90K + equity",
# "- Up to 120k", "– 80k-100k") when closed by a delimiter, "/yr", "+ <comp>" or a comp word,
# excluding "401k" and technical specs ("4K Video", "100k+ users", "20k-50k GPU Cluster",
# "128k/256k Context").
_COMP_WORDS = (
    r"(?:equity|bonus|ote|base|total|per|p\.?a\.?|yr|year|annum|gross|brutto|"
    r"salary|comp|stock|rsus?|shares|commission|benefits|options|tc)"
)
_K_NUM = r"(?!401k\b)(?:[2-9]\d|[1-9]\d{2})(?:\.\d+)?k\b"
_K_CLOSE = (
    r"(?:\s*(?:[)\]|·,;]|$)"
    r"|\s*/\s*(?:yr|year|annum|p\.?a\.?)\b"
    r"|\s*\+\s*(?:[)\]|·,;]|$|" + _COMP_WORDS + r"\b)"
    r"|\s+" + _COMP_WORDS + r"\b)"
)
_MONEY = re.compile(
    r"(?:\bup\s+to\s+|\b(?:c|ca|circa|est|estimated)\.?\s?|~\s?)?"
    r"(?:[$€£]\s?\d"
    r"|\b\d[\d.,]*\s?k?\s?(?:€|(?:eur|usd|gbp|chf)\b)"
    r"|\b(?:eur|usd|gbp|chf)\s?\d"
    r"|\b" + _K_NUM + r"(?:\s*(?:[-–—/]|to)\s*" + _K_NUM + r")?(?=" + _K_CLOSE + r"))",
    re.I,
)

# Where a title's trailing pieces start. Spaced hyphens only: "AI-Engineer" is one word.
# HIR-742: "::" too, and a hyphen glued to the word before it but spaced after ("Chicago,
# IL- ONSITE 2X Week- FreeWheel").
# HIR-929: never split a hanging hyphen before a joining word ("Voll- oder Teilzeit",
# "Remote- oder Hybrid", "Front- und Backend").
_SEPARATOR = re.compile(
    r"\s+(?:·|\||-{1,2}|–|—|//)\s*|\s*(?:·|\||::)\s*|\s+(?:–|—)"
    r"|(?<=\w)-\s+(?!(?:(?i:oder|und|sowie|bzw\.?|bis|and|or)\b|[&/]))"
    # HIR-998: ": Python : New York" (job 4369), a colon with a space on both sides
    r"|\s+:\s+"
    # HIR-937: "Entwickler--remote/Frankfurt" (job 1007); glued, so only before a work mode
    r"|(?<=\w)--(?=(?i:remote)\b)"
    # HIR-1129: "Engineer/SRE-100% Remote" (job 1565)
    r"|(?<=[\w)])-(?=(?i:100%\s+remote)\b)"
    # HIR-648: "Need AI-DLC Developer-NO C2C" (job 2111)
    r"|(?<=[\w)])-(?=(?i:no\s+(?:cpt|opts?|c2c|h-?1b|w-?2))\b)"
)

_BOARD = re.compile(
    r"^(?:view role|view job|apply now|apply|jobs? at\b.*|careers?(?: at\b.*)?|hiring now|now hiring|new|"
    r"linkedin|indeed|stepstone|glassdoor|learn4good|xing|join|welcome to the jungle|neu)$"
    # a board's count of openings: "5 vacatures", "3 positions" (HIR-702)
    r"|^\d+\s+(?:vacatures?|vacancies|vacancy|positions?|openings?|stellen)$"
    r"|\b\d+\+?\s+(?:minutes?|hours?|days?|weeks?|months?)\s+ago\b"
    # HIR-742: a working week ("4×9 Werken"), years of experience asked ("10+ Years exp. in
    # Seattle, WA"), and who may apply ("No CPT/OPTs", "W2 Only")
    r"|^\d\s*[x×]\s*\d{1,2}(?:\s+(?:werken|uur|stunden|hours))?$"
    r"|^\d+\+?\s*(?:years?|yrs?)\b(?:\s+(?:of\s+)?(?:exp\b|experience))"
    r"|^(?:no\s+)?(?:cpt|opts?|c2c|h-?1b|w-?2)(?:\s*/\s*(?:cpt|opts?|c2c|h-?1b|w-?2))*(?:\s+only)?$"
    # HIR-937: "(Hiring for US Enterprise Customer)" (jobs 4307, 3960)
    r"|^hiring for us enterprise customer$"
    # HIR-1129: who may apply, when and where (jobs 4487, 4491, 4531), and a request number
    # (job 4051)
    r"|^locals(?:\s+only)?$|^location\s*:?\s*open$|^(?:for\s+)?german\s+residents?\s+only$"
    r"|^sofort\s+einstellen$|^said\s+\d{2}-\d{4,}$",
    re.I,
)
# How long ago a board says the job was posted: "a day ago", "6 hours ago", "3d ago" (HIR-720).
_AGO = r"\b(?:an?|one|\d+\+?)\s*(?:[dhw]|mo|mins?|minutes?|hrs?|hours?|days?|weeks?|months?|years?)\s+ago\b"
# A scrape row that ends in that time: the title is what comes before the employer's name.
_AGO_TAIL = re.compile(_AGO + r"\W*$", re.I)
# A scrape row that opens with the board's badge, the employer and that time ("CO Coinflow
# Financial Services 4 months ago Machine Learning Engineer", "P Open role · via a16z Speedrun
# 3d ago Staff …"): the title is what follows the time.
_AGO_LEAD = re.compile(r"^.{0,80}?" + _AGO + r"\s+(?=\S+\s+\S)", re.I)
# A board's own label in front of the title it rewrote (job 3661, talents.vaia.com).
_LABEL = re.compile(r"^(?:cleaned\s+)?original\s+title\s*:\s*", re.I)
# The gender marker that board adds to every title it rewrites, US jobs included.
_GENDER_TAIL = re.compile(r"\s*\(\s*" + _GENDER + r"\s*\)\s*$", re.I)
# TikTok's row: "<title> San Jose Regular R&D Job ID: A140436"; "- USDS" is its US unit's label.
_REGULAR_RD = re.compile(r"\s+Regular\s+R&D\b.*$", re.I)
_USDS = re.compile(r"\s+-\s+(?-i:USDS)$")
# A German board's category list after the title: "- Anwendungsentwicklung, Ingenieur",
# "- Datenbankentwicklung/BI, Ingenieur", "- Anwendungsentwicklung, Ingenieurwesen" (absolventa
# and the boards that copy it). Two or more of these words, comma-separated, and nothing else.
_CATEGORY = re.compile(
    r"^(?:anwendungsentwicklung|softwareentwicklung|datenbankentwicklung(?:/bi)?|it-security|"
    r"it-sicherheit|consulting|beratung|it-beratung|ingenieur|ingenieurwesen|"
    r"system engineering(?:\s*/\s*admin)?|forschung (?:&|und) entwicklung|projektmanagement|informatik)$",
    re.I,
)
# Recruiters and job boards a title names after a dash (HIR-720): "- Selby Jennings",
# "- Orbis Consultants London". Only names seen in stored titles; a bare web address
# ("- Jobbird.com") is a board too.
_RECRUITER = re.compile(
    r"^(?:selby jennings|orbis consultants|nigel frank(?: international)?|harnham|jefferson frank)"
    r"\b(.*)$",
    re.I,
)
_WEB_ADDRESS = re.compile(r"^[\w-]+\.(?:com|de|nl|co\.uk|uk|io|net|org|eu)$", re.I)
# The Dutch "Word …" ("Become …") in front of the title (job 3706, a Dutch agency).
_WORD = re.compile(r"^Word\s+(?!(?:processing|embeddings?|press)\b)(?=\S+\s+\S)", re.I)
# HIR-648: recruiter "Need …" in front of the title ("Need AI-DLC Developer-NO C2C", job 2111).
_NEED = re.compile(r"^Need\s+(?=\S+\s+\S)", re.I)
# "-Only consultants local to Austin TX", "- Need only local to Austin TX": who may apply, not
# the job.
_LOCAL_ONLY = re.compile(r"(?:\s+-\s+|-)(?:need\s+)?only\s+(?:[\w-]+\s+){0,2}local\s+to\b.*$", re.I)
_REQ_ID = re.compile(r"^(?:#|id\s*:?\s*)?[A-Z]{0,4}-?\d{4,}$", re.I)

# HIR-929: German and English hanging-hyphen working-hours shorthands ("Voll- oder Teilzeit",
# "Voll- und Teilzeit", "Teil- oder Vollzeit", "Full- or Part-Time").
_HOURS_PHRASE = (
    r"voll-\s*(?:oder|und|sowie|bzw\.?|bis|&|/)\s*teilzeit"
    r"|teil-\s*(?:oder|und|sowie|bzw\.?|bis|&|/)\s*vollzeit"
    r"|full-\s*(?:or|and|&|/)\s*part[\s-]?time"
    r"|part-\s*(?:or|and|&|/)\s*full[\s-]?time"
)
_HOURS = re.compile(
    r"\b(?:" + _HOURS_PHRASE + r"|vollzeit|teilzeit|full[\s-]?time|part[\s-]?time)\b",
    re.I,
)

# Words that say how or where, never what: a piece made only of these and place names is
# not part of the title.
_MODE_WORDS = re.compile(
    r"\b(?:remote|remotely|hybrid|on-?site|in-?office|office|home ?office|wfh|fully|first|friendly|"
    r"flexible|based|only|with|equity|w2|c2c|or|oder|and|und|sowie|bzw\.?|in|within|from|anywhere|"
    # HIR-998 / HIR-1079: "Vollzeit (40h)" (job 4441), "(40 h)", "(40 Std)", "(40 Std.)",
    # "(40 Stunden)", "(40h/Woche)", "(40 Std./Woche)" — before \d+%? so the number alone is
    # not consumed before the unit.
    r"worldwide|global|possible|days?|week|months?|asap|"
    r"[1-4]\d\s?(?:h|std\.?|stunden)(?:\s*/\s*woche)?|\d+%?|"
    # HIR-720: "– Full Time", "Minneapolis or Chicago Preferred, Remote Considered"
    # HIR-929: "Voll- oder Teilzeit", "Voll- und Teilzeit", "Teil- oder Vollzeit"
    + _HOURS_PHRASE
    + r"|full[\s-]?time|part[\s-]?time|vollzeit|teilzeit|preferred|considered|"
    # HIR-742: "Home-Office", "ONSITE 2X Week", "local to NY", "Local to Tri state", "or remote
    # but nearby", "(Pacific Time)", "Equity & High Impact"
    r"home-office|\d+x|local(?:\s+(?:to|within|in))?|tri[\s-]?state|but\s+nearby|nearby|"
    r"(?:pacific|eastern|central|mountain)\s+time(?:\s+zone)?|pst|pdt|cet|cest|high[\s-]impact|"
    # HIR-998: "- Freelance - Freelance" (job 3377)
    r"freelance|"
    # HIR-770: "– Hybrid Role", "– Flexible Work", "- 12+ Monate"
    r"role|work|monate|monaten|"
    # HIR-937: "(Remote / Mobil möglich)" (job 4341); "mobil" alone may be what the job builds
    r"(?:mobil\s+)?möglich|"
    # HIR-648: "(Remote Eligible)" (jobs 1668, 1845)
    r"eligible)\b",
    re.I,
)
# A word that says how the job is worked, not where (HIR-770): a piece needs one of these to be
# dropped from the middle of a title or from one end of a comma list.
_WORK_MODE = re.compile(
    r"\b(?:remote|remotely|hybrid|on-?site|in-?office|home[\s-]?office|wfh|flexible)\b", re.I
)
# A start month on its own after a dash: "- Januar", "- January 2027" (HIR-770, job 953).
_MONTH = re.compile(
    r"^(?:ab\s+|from\s+|start\s+)?(?:januar|februar|märz|maerz|april|mai|juni|juli|august|"
    r"september|oktober|november|dezember|january|february|march|may|june|july|october|"
    r"december)(?:\s+\d{4})?$",
    re.I,
)
# A security clearance asked for: "DV Required", "SC Cleared", "DV Clearance" (HIR-770, job
# 1194). Who may apply, not the job.
_CLEARANCE = re.compile(
    r"^(?:edv|dv|sc|ctc|bpss|ts/sci|ts|top secret|security)\s*(?:clear(?:ed|ance)\s*)?"
    r"(?:required|needed|essential|eligible|only)$"
    r"|^(?:edv|dv|sc|ctc|bpss|ts/sci)\s+clear(?:ed|ance)$"
    # HIR-937: "- Eligible for SC" (job 4350)
    r"|^eligible\s+for\s+(?:edv|dv|sc|ctc|bpss)(?:\s+clearance)?$",
    re.I,
)
# A board's code after a work mode in brackets: "NYC (Hybrid) PTQ" (HIR-770, job 2560).
_MODE_CODE = re.compile(r"(\((?i:remote|hybrid|on-?site)\))\s+[A-Z]{2,4}$")
_EU_PLACES = (
    "Europe",
    "European Union",
    "EU",
    "EMEA",
    "DACH",
    "Germany",
    "Deutschland",
    "Austria",
    "Österreich",
    "Netherlands",
    "Nederland",
    "Belgium",
    "France",
    "Spain",
    "Portugal",
    "Italy",
    "Ireland",
    "Poland",
    "Sweden",
    "Denmark",
    "Finland",
    "Czechia",
    "Czech Republic",
    "Greece",
    "Romania",
    "Hungary",
    "Luxembourg",
    "Estonia",
    "Latvia",
    "Lithuania",
    "Croatia",
    "Bulgaria",
    "Slovakia",
    "Slovenia",
    "Cyprus",
    "Malta",
    "Paris",
    "Madrid",
    "Barcelona",
    "Lisbon",
    "Dublin",
    "Vienna",
    "Wien",
    "Zurich",
    "Zürich",
    "Cologne",
    "Köln",
    "Düsseldorf",
    "Stuttgart",
    "Leipzig",
    "Dresden",
    "Hannover",
    "Nuremberg",
    "Nürnberg",
    "Rotterdam",
    "Utrecht",
    "Eindhoven",
    "The Hague",
    "Brussels",
    "Copenhagen",
    "Stockholm",
    "Warsaw",
    "Prague",
    "Milan",
    "Rome",
    "Athens",
    "Helsinki",
    "Oslo",
    "Edinburgh",
    "Manchester",
    "Cambridge",
    "Oxford",
    "Toronto",
    "Montreal",
    "Vancouver",
    "Bangalore",
    "Bengaluru",
    "Tel Aviv",
    "Sydney",
    "Melbourne",
    "Tokyo",
    "Singapore",
    "Remote US",
    "Bay Area",
    "Silicon Valley",
    "Palo Alto",
    "Menlo Park",
    "Redwood City",
    "Denver",
    "Atlanta",
    "Washington",
    "Washington DC",
    "Pittsburgh",
    "Philadelphia",
    "Miami",
    "Dallas",
    "Houston",
    "San Diego",
    "Portland",
    "Raleigh",
    "Salt Lake City",
    "Phoenix",
    "Minneapolis",
    "Detroit",
    "Columbus",
    "Madison",
    # HIR-742
    "San Antonio",
    "Frankfurt am Main",
    "Bochum",
    "Burghausen",
    "Bielefeld",
    "Augsburg",
    "Mainz",
    # HIR-998: "- …, Hartford, CT, Princeton, NJ, Newark" (job 4367); ", UKI", the UK and
    # Ireland (job 4429)
    "Hartford",
    "Princeton",
    "Newark",
    "UKI",
    # HIR-775: "… Engineer in New York City" (job 2561); "New York" alone left "City" over.
    "New York City",
    # HIR-1129: jobs 4018, 4011, 3645, 3342. The small towns only with their state.
    "Reno, NV",
    "FiDi",
    "Webster, Massachusetts",
    "Massachusetts",
    "The Netherlands",
    # HIR-1225: "Location : Boston MA or Charlotte" (job 4579)
    "Charlotte",
    # HIR-648: "Senior Full-Stack AI Engineer — Shoreditch" (job 1912)
    "Shoreditch",
)
_PLACE_NAMES = re.compile(
    r"(?<![\w.])(?:"
    + "|".join(
        re.escape(n)
        for n in sorted(
            {a for aliases in geo.CITIES.values() for a in aliases}
            | set(_EU_PLACES)
            | {"SF", "NY", "LA"},
            key=len,
            reverse=True,
        )
    )
    + r")(?!\w)",
    re.I,
)
# US state codes, in capitals only; the ones that are also a word ("IN", "OR", "ME") are left out.
_STATE_CODES = re.compile(
    r"(?<![\w.])(?-i:CA|NY|WA|MA|TX|IL|CO|NJ|GA|NC|VA|PA|FL|UT|AZ|MN|MI|OH|DC|MD|CT|WI"
    # and the country codes a board writes after a European city ("Berlin, DE", HIR-742)
    r"|DE|NL)(?!\w)"
)


# Legal-form endings a company name may or may not carry: "CADFEM Germany GmbH" and
# "CADFEM" name the same employer.
_LEGAL = re.compile(
    r"\b(?:gmbh|ag|se|kg|ug|mbh|co|llc|inc|ltd|limited|plc|bv|b\.v|nv|sa|sas|sarl|srl|spa|ab|as|oy|"
    r"corp|corporation|company|group|holding|holdings|"
    # HIR-807: generic endings too, "- Realfy Solutions" for the stored "Realfy" (job 4163)
    r"solutions|technologies|labs)\b\.?",
    re.I,
)


def _company_words(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", _LEGAL.sub(" ", name)).lower().split())


def _other_names(title: str, company: str | None) -> list[str]:
    """The stored employer's other names that the title holds ("Slalom Consulting" for the
    stored "Slalom", HIR-1224). Only the names listed in app/employer.py, never a product,
    and not across a dash or bar: in "at Slalom - Consulting" the last word is a team."""
    names = employer.title_names(company)
    if not names:
        return []

    def words(s: str) -> str:
        return f" {_company_words(re.sub(r'\s[-–—|·]\s', ' _ ', s))} "

    held = words(title)
    return [n for n in names if words(n) in held]


def _is_company(piece: str, company: str | None) -> bool:
    """The piece is the stored employer's name, give or take its legal form and a place
    ("CADFEM Germany GmbH" for CADFEM, HIR-592)."""
    if not company:
        return False
    want, got = _company_words(company), _company_words(piece)
    if not want or not got:
        return False
    if got == want:
        return True
    return got.startswith(want + " ") and _is_place_or_mode(got[len(want) :])


# "at <Company> <City>, <State>" at the end (HIR-592): what follows the last " at " is an
# employer and its place, never the job. Only when it ends in "<Place>, <State or place>",
# so "Head of AI at Scale" keeps its words.
_AT_PLACE = re.compile(r"\s+at\s+((?:(?!\sat\s).)+?)\s*,\s*([^,]+)$")
# "in <City>, <State>" or "in <City>" at the end (HIR-580): a board's place tail. Only when
# all of it is a named place, so "Data Scientist in Machine Learning" keeps its words.
_IN_PLACE = re.compile(r"\s+in\s+([^,]+(?:,\s*[^,]+)?)$")
# "at <the stored employer>" at the end (HIR-580): left once the place after it has gone.
_AT_TAIL = re.compile(r"\s+at\s+((?:(?!\sat\s).)+)$")


# A slogan after the title (HIR-702): "| Build AI That Ships", "— Power the Future of Travel",
# "| jij bouwt de AI in onze toepassingen". A piece of three or more words that opens like a
# sentence: a call to action, or a "you"/"we". A role's subtitle ("| NLP", "— Recommendations",
# "- Design Systems") is shorter or opens with a noun, and stays. HIR-928: team and product names
# ("Help Center AI", "Help Desk Automation", "Transform Language Models Team", "Our World in Data",
# "Empower Team, Machine Learning") are not slogans.
_SLOGAN_TEAM_NOUN = (
    r"\b(?:team|squad|group|org|organi[sz]ation|unit|pod|division|department|center|centre|desk)\b"
)
_SLOGAN_SENTENCE = (
    r"\b(?:the|our|your|us|a|an|this|that|what|how|every|all|next|to|for|with|into|of|"
    r"everyone|world|future|missions?|at\s+scale|real[\s-]world|millions|billions)\b"
)
_SLOGAN = re.compile(
    r"^(?:"
    r"(?:you|you'll|we|we're|jij|je|wij|du|wir|ihr|vous|nous)\b\S*\s+\S+\s+\S+"
    r"|join\s+(?:us|our|the|a|an|this|one)\b\S*\s+\S+"
    r"|(?:our|your)\s+(?:(?:mission|vision|next|future|career|role|impact|journey|opportunity)\b\s+\S+"
    r"|\S+\s+(?:is|are|will|can|starts?|builds?|helps?|shapes?|powers?|makes?|creates?)\b)"
    r"|(?!.*" + _SLOGAN_TEAM_NOUN + r")(?:"
    r"build(?!\s+(?:systems?|tools?|tooling|infra\w*|release|&|and)\b)\s+\S+\s+\S+"
    r"|power\s+(?:the|our|your)\b\S*\s+\S+"
    # HIR-1129: "— Protect Next-Gen Intelligence" (job 4479)
    r"|protect\s+(?:the|our|your|next)\b\S*\s+\S+"
    # HIR-742: "— Own What Ships"; HIR-928: require a sentence-like word after the verb
    r"|(?:shape|help|make|create|transform|redefine|reinvent|solve|empower|accelerate|"
    r"revolutioni[sz]e|own)(?=.*" + _SLOGAN_SENTENCE + r")\b\S*\s+\S+\s+\S+"
    r")"
    # "From Vision Breakthroughs to Product"
    r"|from\s+\S.*\s+to\s+\S+"
    # HIR-1129: "— Models to Deployment" (jobs 4507, 4171)
    r"|models\s+to\s+(?:deployment|production)$"
    r")",
    re.I,
)
# learn4good writes "(" as ";" (HIR-702): "Machine Learning Engineer; Clinical AI" is
# "Machine Learning Engineer (Clinical AI)". Only one short last piece with no bracket in it.
_SEMI_PAREN = re.compile(r"^([^;]+?)\s*;\s*([^;()\[\]]{1,40})$")
# "<Employer>: <title>" at the start (HIR-702); only when it is the stored employer.
_COMPANY_PREFIX = re.compile(r"^([^:]{2,60}):\s+(.+)$")


# HIR-742 ----------------------------------------------------------------------------------
_GENDER_PAREN = r"\(\s*" + _GENDER + r"\s*\)"
# "(m/w/d),Burghausen", "(m/w/d),Bielefeld,Augsburg,Ol...": a board's place list glued to the
# marker by a comma with no space (jobs 3334, 121).
_GENDER_COMMA_LIST = re.compile(r"(" + _GENDER_PAREN + r")\s*,(?=[^\s,]).*$", re.I)
# "(m/w/d)Berlin - Hybrides Arbeiten…": a place glued to the marker with no space (job 1909).
_GENDER_GLUED = re.compile(r"(" + _GENDER_PAREN + r")(?=[^\W\d_])", re.I)
# "(m/w/d) Bochum oder remote": a place or work mode after the marker, no separator (job 1758).
_GENDER_THEN = re.compile(r"(" + _GENDER_PAREN + r")\s+([^()|·–—:;]+)$", re.I)
# "… Frankfurt am Main (m/w/d)": a place right before a closing marker (job 3795).
_GENDER_END = re.compile(r"\s+(" + _GENDER_PAREN + r")$", re.I)
# A German start date at the end: "ab März 2027", "ab sofort", "ab 01.03.2027" (job 1758).
_START_DATE = re.compile(
    r"\s+ab\s+(?:sofort|(?:januar|februar|märz|maerz|april|mai|juni|juli|august|september|"
    r"oktober|november|dezember)\s+\d{4}|\d{1,2}\.\d{1,2}\.\d{2,4})\s*[→]?\s*$",
    re.I,
)
# A board's badge in square brackets: "[updated]" (job 1014).
_BADGE = re.compile(r"\s*\[(?:updated|new|neu|reposted|urgent)\]\s*", re.I)
# HIR-930: a leading square-bracket badge ("[Remote] AI Engineer", "[Berlin] AI Engineer").
_LEAD_BRACKET = re.compile(r"^\[([^\[\]]+)\]\s*")
# A closing "NEW" in capitals (jobs 2175, 1066) and "Exp." for "experience" (job 2767).
_NEW_TAIL = re.compile(r"\s+NEW$")
_EXP_TAIL = re.compile(r"\s+Exp\.$")
# A Dutch board's "Vacature in Amsterdam:" (job 3807) and "Hiring - " (job 1849) in front.
_VACATURE = re.compile(r"^vacatures?\s+in\s+[^:|]{2,40}:\s+", re.I)
_HIRING = re.compile(r"^(?:now\s+|we'?re\s+)?hiring\s*[-–—:|]\s+", re.I)
# A board's "<Company> is hiring:" in front (HIR-775, job 2561: "James Search Group is
# hiring: Machine Learning Engineer in New York City"). Only with the colon, so a title that
# merely contains the words keeps them.
_IS_HIRING = re.compile(r"^[^:]{2,60}?\s+is\s+(?:now\s+)?hiring\s*:\s+(?=\S)", re.I)
# A requisition number in front: "R-10068105 " (job 3300), "741/B - " (jobs 960, 942).
_LEADING_REQ = re.compile(r"^(?:[A-Z]{1,3}-\d{5,}|\d{6,}|\d{2,5}/[A-Z]\s*[-–])\s+")
# A work mode in front of a level or a role word: "Remote Backend Engineer" (job 3806),
# "On-Site AI Software Engineer" (job 3769), "Remote-Friendly Staff Software Engineer" (job 1787),
# "Remote A/AI ML Engineer" (job 3120). "Hybrid Cloud", "Remote Sensing" stay.
_LEAD_MODE = re.compile(
    r"^(?:remote(?:[\s-](?:friendly|first|only|eligible))?|on-?site|hybrid)\s+"
    r"(?=(?:senior|sr\.?|staff|principal|lead|junior|a/ai|ai|ml|nlp|"
    r"llm|backend|back-end|frontend|full[\s-]?stack|software|machine|python|genai|applied|"
    # HIR-998: "Remote Healthcare AI/ML Engineer" (job 4391)
    r"enterprise\s+ai|healthcare\s+ai|"
    # HIR-930: "Remote Data Scientist", "Remote Research Scientist", "Remote KI-Entwickler"
    r"data|research|ki)\b)",
    re.I,
)
# A slogan after ":" ("Spatial AI Engineer: From Vision Breakthroughs to Product", job 3748).
# Kept for scripts/retrack_cut_ai_titles_hir927.py, which reads _COLON_TAIL directly.
_COLON_TAIL = re.compile(r":\s+([^:]+)$")
# HIR-894: cut only up to the next separator so a specialism after it stays.
_COLON_SEP = re.compile(r":\s+")
_COLON_PIECE_END = re.compile(_SEPARATOR.pattern + r"|:\s+")
# After ":" only, "Lead" opening a phrase with no role noun is a call to action too ("AI
# Engineering Manager: Lead Production-Ready AI", job 3757). After a dash or in brackets it is
# often a level ("(Lead I - ML Engineering)"), so it is not a slogan there.
_COLON_LEAD = re.compile(
    r"^lead\s+(?!(?:i|ii|iii|iv|\d)\b)(?!.*\b(?:engineer|developer|scientist|architect|manager|"
    r"researcher|designer|analyst|consultant|engineering|science|research)s?\b)\S+\s+\S+",
    re.I,
)
# learn4good's "Senior Software Engineer; Backend; AI/ML" for "Senior Software Engineer
# (Backend) - AI/ML" (job 968): a one-word middle piece only.
_SEMI_THREE = re.compile(r"^([^;()]+?)\s*;\s*([\w/+&.-]+)\s*;\s*([^;()]{1,40})$")


# HIR-807 ----------------------------------------------------------------------------------
# A repost board's (talents.vaia.com) row: "A <title> <Company> via Greenhouse Remote - USA
# Software" (job 4117). What follows " via <careers system>" is the board's place and category,
# never the job; the "A " in front is the board's too.
_ATS = (
    r"(?:greenhouse|lever|ashby|workday|workable|smartrecruiters|recruitee|personio|bamboohr|"
    r"jobvite|icims|teamtailor|breezy(?:\s*hr)?|jazzhr|rippling|pinpoint|dover|join\.com)"
)
_VIA_ATS = re.compile(r"\s+via\s+" + _ATS + r"\b.*$", re.I)
_A_PREFIX = re.compile(r"^An?\s+(?=[A-Z])")
# The same board's posting text opens with the title it had before the employer was glued on:
# "Senior Staff Machine Learning Engineer, Post Training via Greenhouse | Location: …".
_TEXT_VIA_ATS = re.compile(r"^\s*(.{3,150}?)\s+via\s+" + _ATS + r"\b", re.I)


# HIR-821 ----------------------------------------------------------------------------------
# A sales tail goes only when the title in front of it holds a job noun.
_JOB_NOUN = (
    r"(?:engineer|developer|scientist|researcher|architect|consultant|analyst|specialist|"
    r"manager|lead|entwickler|ingenieur)(?:s|in)?"
)
_HAS_JOB_NOUN = re.compile(r"\b" + _JOB_NOUN + r"\b", re.I)
# "— Production Impact" (job 4192), "- Enterprise Impact & Travel" (1874), "- Profitable AI
# Startup" (4185), "| Legal AI Startup" (3396), ": End-to-End Production Delivery" (4172),
# "- Deploy LLMs & RAG" (4173). A closed list before "Impact", so "Social Impact" and
# "Economic Impact" (teams) stay; "Startups" (Anthropic's and OpenAI's team) stays.
# HIR-937: "— Global Impact" (job 4316), "— Mission Impact" (4311), "— Power AI at Scale"
# (4323, 4124). "Production AI at Scale" names the work and stays.
# HIR-894: "Deploy Team" (and similar team/org/tooling names) is a team, not a sales line.
_DEPLOY_TEAM = (
    r"(?:team|squad|group|org|organi[sz]ation|unit|pod|division|department|crew|guild|tribe|"
    r"chapter|engineering|tools?|tooling|infra\w*)"
)
_SALES = re.compile(
    r"^(?:(?:customer|enterprise|production|business|global|mission)\s+impact(?:\s*&\s*travel)?"
    r"|(?:[\w-]+\s+){0,3}start-?up"
    r"|end[\s-]to[\s-]end\s+(?:\w+\s+){0,2}delivery"
    r"|deploy\s+(?!.*\b" + _DEPLOY_TEAM + r"\b)\S.*"
    r"|power\s+ai\s+at\s+scale)$",
    re.I,
)
# HIR-937: "Contract ML Engineer — LA, ML & Cloud" (job 4313). It names a place, so it goes
# only when places may, and only this wording: "— London, NLP & Speech" names a specialism.
_LA_ML_CLOUD = re.compile(r"^LA, ML & Cloud$")
# " -Microsoft AI tools" (job 4349): the dash gets its missing space. Never after a joining
# word, where the hyphen is the German one that stands for a word part ("Daten und -Analyse",
# "Datenmanagement sowie -Analyse", HIR-962).
_DASH_NO_SPACE = re.compile(
    r"(?<![&,/])"
    r"(?<!(?i:\bund))(?<!(?i:\boder))(?<!(?i:\bsowie))"
    r"(?<!(?i:\bbzw\.))(?<!(?i:\bbis))(?<!(?i:\band))"
    r"\s-(?=[A-ZÄÖÜ])"
)
_FIELD = re.compile(r"^(?:fin|health|insur|ad|ed|prop|legal|bio|med)[\s-]?tech$", re.I)
_PRODUCTION = re.compile(r"^production\s+", re.I)
_NAMES_AI = re.compile(
    r"\b(?:ai|ki|ml|mle|mlops|llms?|llmops|genai|rag|nlp|agentic|machine learning|"
    r"deep learning)\b",
    re.I,
)
_FORWARD_DEPLOYED = re.compile(r"\b(?:forward[\s-]deployed|fde)\b", re.I)
# "… (all genders). Job in Hamburg German Careers" (job 2627): the board's own words.
_JOB_IN = re.compile(r"\s*[.|·–—-]\s*jobs?\s+in\s+", re.I)
# "Research Engineer Remote" (job 4205), "Engineer (fmd) Remote" (1064): no separator. Only
# right after a job noun or a bracket, so "Cloud & Remote" stays.
_REMOTE_TAIL = re.compile(r"(?:\b" + _JOB_NOUN + r"|\))(\s+remote)$", re.I)
# HIR-648: "Marketing AI Marketing Engineer Remote (EU) or Hamburg office" (job 1598): a work
# mode and place tail with no separator right after a job noun or closing bracket.
_MODE_PLACE_TAIL = re.compile(
    r"(?:\b" + _JOB_NOUN + r"|\))(\s+(?:remote|hybrid|on-?site)\b.+)$", re.I
)
# HIR-648: "Vision-Based AI Engineer (Remote/Hybrid) with Stock Options" (job 3138).
_PERK_TAIL = re.compile(
    r"\s+with\s+(?:stock\s+options|equity)(?:\s+(?:and|&)\s+(?:stock\s+options|equity))?$",
    re.I,
)
# HIR-648: "Staff Machine Learning Engineer — Risk & AI OKX Est." (job 3304): a truncated salary
# estimate ("Est. $...") left behind after the figure was cut off.
_EST_TAIL = re.compile(r"\s+(?:OKX\s+)?Est\.$")
# LinkedIn's "· TypeScript / Node.js" and "· Baugewerbe / Construction" (job 2241): only
# after "·", and the trade only in German ("Construction" alone may be the role's own field).
_CODE = r"(?:typescript|javascript|node\.?js|react|next\.?js|python|java|kotlin|go|c\+\+|c#)"
_DOT_TAIL = re.compile(
    r"^(?:" + _CODE + r"(?:\s*/\s*" + _CODE + r")+|baugewerbe(?:\s*/\s*construction)?)$", re.I
)


# HIR-998 ----------------------------------------------------------------------------------
# "| YC-Backed AI Startup" (job 4374): who funds the employer, never the job. Unlike the other
# sales tails it goes even when nothing else names AI.
_BACKED = re.compile(r"^[\w&.]+(?:\s+[\w&.]+){0,2}-backed\s+(?:[\w-]+\s+){0,2}start-?up$", re.I)
# "— Hybrid Remote for EdTech AI" (job 4387): a work mode and the employer's field.
_MODE_FOR_FIELD = re.compile(
    r"^(?:(?:remote|hybrid|on-?site)\s+)+for\s+(?:fin|health|insur|ad|ed|prop|legal|bio|med)"
    r"[\s-]?tech(?:\s+ai)?$",
    re.I,
)
_CODE_ONLY = re.compile(r"^" + _CODE + r"$", re.I)
# In a recruiter's "|" list next to skills, but not on the skill list themselves (job 4413).
_LIST_WORD = re.compile(r"^(?:gpus?|optimi[sz]ation)$", re.I)
# TikTok's US unit, also without the "Regular R&D" row (jobs 4397, 3770).
_USDS_UNIT = re.compile(r"\bUSDS\b")
# BAE Systems' code for its National Security unit (job 4450). Only this code: "GTM- " or
# "ML- " in front may be the team or the role's own field.
_NSL = re.compile(r"^NSL\s?-\s+(?=\S+\s+\S)")
_JOB_NOUN_END = re.compile(r"\b" + _JOB_NOUN + r"$", re.I)


# HIR-1079: domain specialisms that tell two AI/ML roles apart ("NLP" vs "Computer Vision").
# Stripping a skill list must never drop these, or two distinct roles at one employer collapse
# into the same cleaned title and merge on the exact-title dedup path.
_SPECIALISMS = frozenset(
    {
        "ai agents",
        "ai safety",
        "agents",
        "agentic ai",
        "alignment",
        "asr",
        "audio",
        "autonomous driving",
        "autonomy",
        "bioinformatics",
        "biomedical ai",
        "computational biology",
        "computational chemistry",
        "computer graphics",
        "computer vision",
        "cv",
        "data science",
        "deep learning",
        "edge ai",
        "embedded ai",
        "evaluation",
        "evals",
        "fine-tuning",
        "finetuning",
        "forecasting",
        "genai",
        "generative ai",
        "gnn",
        "gnns",
        "graph neural networks",
        "inference",
        "information retrieval",
        "knowledge graphs",
        "large language model",
        "large language models",
        "llm",
        "llmops",
        "llms",
        "machine learning",
        "ml",
        "mlops",
        "multimodal",
        "natural language processing",
        "nlp",
        "perception",
        "post-training",
        "pre-training",
        "rag",
        "ranking",
        "recommendation systems",
        "recommendations",
        "recsys",
        "reinforcement learning",
        "retrieval augmented generation",
        "retrieval-augmented generation",
        "rl",
        "rlhf",
        "robot learning",
        "robotics",
        "safety",
        "search",
        "speech",
        "time series",
        "time-series",
        "tts",
        "vision",
        "voice",
        "world models",
        "3d vision",
    }
)
_FREELANCE_TITLE = re.compile(r"\bfreelance(?:r)?\b", re.I)


def _is_specialism(item: str) -> bool:
    norm = " ".join(item.lower().split())
    return norm in _SPECIALISMS or (norm.endswith("s") and norm[:-1] in _SPECIALISMS)


def is_freelance_title(title: str | None) -> bool:
    """True when the raw title names a freelance contract ("AI Engineer (Freelance)",
    "AI Engineer - Freelance - Freelance"). Used by ingest/repair/dedup so removing
    "Freelance" from the displayed title does not merge a freelance role into the same
    employer's permanent role when their texts differ (HIR-1079)."""
    return bool(title and _FREELANCE_TITLE.search(title))


def _drop_skill_pipes(t: str) -> str:
    """ "Machine Learning Engineer | Python | Pytorch | Distributed Training | Optimisation |
    GPU" (job 4413) → the title in front. Four or more pieces, each a skill or one of two words
    such lists add, at least one a programming language; and only when the title in front holds
    a job noun and names AI itself, so the family never hangs on the list. Any specialism in
    the list (NLP, LLMs, Computer Vision, …) stays (HIR-1079)."""
    head, *pieces = (p.strip() for p in t.split("|"))
    if (
        len(pieces) >= 4
        and _HAS_JOB_NOUN.search(head)
        and _NAMES_AI.search(head)
        and any(_CODE_ONLY.match(p) for p in pieces)
        and all(_is_skill(p) or _is_specialism(p) or _LIST_WORD.match(p) for p in pieces)
    ):
        kept = [p for p in pieces if _is_specialism(p)]
        result = " | ".join([head, *kept])
        if _same_track(t, result):
            return result
    return t


def _drop_short_employer(t: str, company: str | None) -> str:
    """ "AI Platform Engineer Group One" for the stored "Group One Trading" (job 4404): the
    employer's name without its closing "Trading", glued on right after a job noun. Only a
    name of two or more words that does not name AI."""
    words = (company or "").split()
    if len(words) < 3 or words[-1].lower() != "trading":
        return t
    name = " ".join(words[:-1])
    head = t[: -len(name)].rstrip()
    if (
        t.lower().endswith(" " + name.lower())
        and not _NAMES_AI.search(name)
        and len(head.split()) >= 2
        and _JOB_NOUN_END.search(head)
    ):
        return head
    return t


def _is_sales_list(piece: str) -> bool:
    """A keyword list that sells the job: skills and then a field ("LLMs, RAG & Fintech", job
    4177), or "Production <skill>" and more skills ("Production Genai, Data Pipelines", job
    4259). "LLMs, RAG & AI Agents" and "Production AI & MLOps" may be the role's own area."""
    items = [i.strip() for i in re.split(r"[,&]", piece)]
    if len(items) >= 3 and _FIELD.match(items[-1]):
        return all(_is_skill(i) for i in items[:-1])
    if "&" in piece or len(items) < 2 or not _PRODUCTION.match(items[0]):
        return False
    return all(_is_skill(_PRODUCTION.sub("", i)) for i in items)


def _sells(piece: str) -> bool:
    piece = piece.strip()
    return bool(_SALES.match(piece) or _BACKED.match(piece)) or _is_sales_list(piece)


def _is_sales_tail(head: str, piece: str) -> bool:
    """The piece after a separator or ":" sells the job and the head is a whole job title. A
    piece that names AI stays when nothing in front of it but other sales pieces does: the
    family is read from it."""
    if not _HAS_JOB_NOUN.search(head) or not _sells(piece):
        return False
    if not _NAMES_AI.search(piece) or _BACKED.match(piece.strip()):
        return True
    return _head_names_ai(head)


def _head_names_ai(head: str) -> bool:
    """The title in front of a piece names AI (or forward-deployed work) by itself, its own
    sales pieces aside."""
    own = " | ".join(p for p in re.split(_SEPARATOR.pattern + r"|:\s+", head) if not _sells(p))
    return bool(_NAMES_AI.search(own) or _FORWARD_DEPLOYED.search(own))


def _names_ai_alone(head: str, piece: str) -> bool:
    """HIR-927: a slogan, keyword list or ":" phrase that is the only part of the title naming
    AI stays, as a sales tail does (HIR-821): the job's family is read from the stored title,
    so cutting "— Build AI That Ships" off "Software Engineer" filed an AI job as software
    engineer, a track the dashboard does not show. The head's own sales pieces do not count."""
    return bool(_NAMES_AI.search(piece)) and not _head_names_ai(head)


def _slogan_or_list(piece: str) -> bool:
    """The two cuts that judge a piece by its wording alone and can take the only AI words
    with them: a slogan, and a keyword list."""
    piece = piece.strip(" ,;:/&+()[]")
    return bool(_SLOGAN.match(piece)) or _is_skill_list(piece)


def _drop_via_ats(t: str, company: str | None, keep_places: bool = False) -> str:
    """ "A <title> <Company> via Greenhouse <Place> - <Category>" → "<title> <Company>", and
    "<title>" when the company is the stored employer. The "A " goes only with that tail.
    keep_places keeps the place the tail names, in brackets: "(Remote - USA)"."""
    via = _VIA_ATS.search(t)
    if not via or via.start() == 0:
        return t
    head = _A_PREFIX.sub("", t[: via.start()]).rstrip()
    head = _drop_glued_company(head, company)
    if len(head.split()) < 2:
        return t
    if keep_places:
        words = re.sub(r"^\s+via\s+\S+\s*", "", via[0], flags=re.I).split()
        # the board's category ("Software") is last; the place is what comes before it
        while words and not _ends_in_place(" ".join(words)) and not _is_work_mode(" ".join(words)):
            words.pop()
        if words:
            return f"{head} ({' '.join(words).strip(_EDGE)})"
    return head


def _title_from_text(title: str, text: str | None) -> str:
    """When a repost board's row ends in " via <careers system> …" and its posting text opens
    with "<the title> via <the same system>", the text's title is the job's: the row is that
    title with the employer glued on. The row's " via …" tail is kept for `clean_title` to
    read. Used only when the row starts with the text's title."""
    via = _VIA_ATS.search(title or "")
    if not text or not via:
        return title
    m = _TEXT_VIA_ATS.match(text)
    if not m:
        return title
    own = _tidy_spaces(m[1])
    row = _A_PREFIX.sub("", _tidy_spaces(title[: via.start()]))
    if len(own.split()) >= 2 and row.lower().startswith(own.lower() + " "):
        return own + title[via.start() :]
    return title


def _drop_place_before_gender(title: str) -> str:
    """ "Machine Learning Engineer Frankfurt am Main (m/w/d)" → "Machine Learning Engineer
    (m/w/d)": a named place right before the closing marker, two words of title kept.
    HIR-648: also strips a stray comma or dash left behind ("Senior AI Engineer, Berlin (m/w/d)")."""
    m = _GENDER_END.search(title)
    if not m:
        return title
    before = title[: m.start()].rstrip()
    head = _drop_glued_place(before)
    if head == before:
        return title
    head = head.rstrip(" ,-–—|·")
    return f"{head} {m[1]}" if head else title


def _strip_gender_tails(title: str) -> str:
    """Places and work modes a board wrote around the gender marker (HIR-742)."""
    m = _GENDER_COMMA_LIST.search(title)
    if m and m.start() > 0:
        return title[: m.start()] + m[1]
    m = _GENDER_GLUED.search(title)
    if m and m.start() > 0 and _PLACE_NAMES.match(title, m.end()):
        return title[: m.end()]
    m = _GENDER_THEN.search(title)
    if m and m.start() > 0 and (_ends_in_place(m[2].strip()) or _is_hours_or_mode(m[2].strip())):
        return title[: m.end(1)]
    return _drop_place_before_gender(title)


_LOST_ALL = re.compile(r"identities|genders", re.I)
_EDGE = " -–—|·,;:/→"
# A "*" right after a letter is a German gender star when each job noun carries one ("Data
# Engineer* / Machine Learning Engineer*", jobs 127 and 134) and stays; one lone star at the end
# ("… Architect*", HIR-1225 job 4619) or after anything else ("(m/w/d)*", job 2619) goes.
_GENDER_STAR = re.compile(r"[^\W\d_]\*$")


def _strip_edges(title: str) -> str:
    while True:
        t = title.lstrip(_EDGE + "*").rstrip(_EDGE)
        if t.endswith("*") and (t.count("*") == 1 or not _GENDER_STAR.search(t)):
            t = t[:-1]
        if t == title:
            return t
        title = t


def _visible(ch: str) -> str:
    """The character itself, "" for a format character (a direction mark), a space for a control,
    private-use or unassigned one (HIR-1225, job 4618: most likely a Windows
    dash the feed garbled, hidden between two spaces)."""
    if ch == "\x92":  # Windows' apostrophe: "Women\\x92s Health"
        return "’"
    category = unicodedata.category(ch)
    if category == "Cf":
        return ""
    return " " if category in ("Cc", "Co", "Cs", "Cn") else ch


def _tidy_spaces(title: str) -> str:
    title = "".join(map(_visible, title))
    return " ".join(_ODD_SPACE.sub(" ", _INVISIBLE.sub("", title)).split())


def _is_place_or_mode(piece: str) -> bool:
    rest = _PLACE_NAMES.sub(" ", piece)
    rest = geo._TITLE_NON_EU_COUNTRY.sub(" ", rest)
    rest = _STATE_CODES.sub(" ", rest)
    rest = _MODE_WORDS.sub(" ", rest)
    return not re.search(r"[^\W\d_]", rest)


def _is_junk(piece: str, keep_places: bool) -> bool:
    piece = piece.strip(" ,;:/&+()[]!")
    if not piece:
        return True
    if _BOARD.search(piece) or _REQ_ID.match(piece) or _MONEY.search(piece):
        return True
    if _MONTH.match(piece) or _CLEARANCE.match(piece):
        return True
    if _SLOGAN.match(piece):
        return True
    if _is_category_list(piece) or _WEB_ADDRESS.match(piece) or _is_skill_list(piece):
        return True
    recruiter = _RECRUITER.match(piece)
    if recruiter and (not recruiter[1].strip() or _is_place_or_mode(recruiter[1])):
        return True
    return not keep_places and _is_place_or_mode(piece)


_TAXONOMY = Path(__file__).resolve().parent.parent / "taxonomy" / "skills.json"


@lru_cache(maxsize=1)
def _skill_names() -> frozenset[str]:
    """Every skill's id, name and aliases from the skill list, in lower case."""
    names = set()
    for skill in json.loads(_TAXONOMY.read_text(encoding="utf-8"))["skills"]:
        for n in (skill["id"], skill["display"], *skill.get("aliases", [])):
            names.add(" ".join(n.lower().split()))
    return frozenset(names)


def _is_skill(item: str) -> bool:
    item = " ".join(item.lower().split())
    return item in _skill_names() or (item.endswith("s") and item[:-1] in _skill_names())


# "Agentic AI", "Generative AI": a kind of AI named in a skill list, not on the skill list.
_KIND_OF_AI = re.compile(r"^[a-z][\w-]*\s+ai$", re.I)


def _is_skill_list(piece: str) -> bool:
    """A board's keyword list after the title: "- LLMs, Agentic AI, Python" (HIR-807, job
    4162). Three or more comma items, at least two of them on the skill list and every other
    one a "<kind> AI". Two items ("- Computer Vision, NLP") may be the role's own area and
    stay."""
    items = [i.strip() for i in piece.split(",")]
    if len(items) < 3 or not all(items):
        return False
    known = sum(_is_skill(i) for i in items)
    return known >= 2 and all(_is_skill(i) or _KIND_OF_AI.match(i) for i in items)


def _is_category_list(piece: str) -> bool:
    """A German board's category list: two or more category words, comma-separated (HIR-720)."""
    items = [i.strip() for i in piece.split(",")]
    return len(items) >= 2 and all(_CATEGORY.match(i) for i in items)


# A piece opening with one of these says where or at what kind of employer, never what the job
# is: "in B2B SaaS AI Startup", "bei Acme", "for a fintech".
_PREPOSITION = re.compile(r"^(?:in|im|at|bei|für|fuer|for|with|mit|an|am|zu)\b", re.I)


def _is_subtitle(rest: str) -> bool:
    """What follows learn4good's gender marker is kept only when it reads as the role's own
    subtitle ("ML Engineering & MLOps", HIR-702 job 138): one piece, no comma (a comma list is
    the board's category list), not a place, work mode, salary or board badge in any wording
    ("Dresden oder remote", "Neu"), and not a "where / at what" phrase ("in B2B SaaS AI
    Startup"). Judged as if places were dropped, so a place never survives here even when the
    place rules read the title."""
    return bool(
        rest
        and "," not in rest
        and ";" not in rest
        and not _PREPOSITION.match(rest)
        and not _is_junk(rest, keep_places=False)
    )


def _ends_in_place(piece: str) -> bool:
    """A comma piece that is a place and nothing else: it names one, and the rest is work
    mode words. "Post-Training" and "Machine Learning" are not."""
    named = (
        _PLACE_NAMES.search(piece)
        or _STATE_CODES.search(piece)
        or geo._TITLE_NON_EU_COUNTRY.search(piece)
    )
    return bool(named) and _is_place_or_mode(piece)


def _is_hours_or_mode(piece: str) -> bool:
    """A phrase that names working hours or a work mode and nothing but places and modes:
    "Voll- oder Teilzeit", "Vollzeit (40h)", "Remote- oder Hybrid" (HIR-929)."""
    return bool((_HOURS.search(piece) or _WORK_MODE.search(piece)) and _is_place_or_mode(piece))


def _is_work_mode(piece: str) -> bool:
    """A piece that only says how the job is worked: "Hybrid (3 days)", "Onsite 4+ Days",
    "Hybrid" (HIR-770), "Voll- oder Teilzeit" (HIR-929). It names no place, so dropping it never
    drops a city."""
    piece = piece.strip(" ,;:/&+()[]")
    return bool(
        piece
        and (_WORK_MODE.search(piece) or _HOURS.search(piece))
        and _is_place_or_mode(piece)
        and not _PLACE_NAMES.search(piece)
        and not _STATE_CODES.search(piece)
        and not geo._TITLE_NON_EU_COUNTRY.search(piece)
    )


def _is_perk_or_mode(item: str) -> bool:
    """A comma item that is a work mode, or only words of the work-mode list with no place
    and at least one letter ("Equity" in "— RL Security, Equity, Hybrid", job 1915)."""
    if _is_work_mode(item):
        return True
    item = item.strip(" ,;:/&+()[]")
    return bool(
        re.search(r"[^\W\d_]", item)
        and _is_place_or_mode(item)
        and not _PLACE_NAMES.search(item)
        and not _STATE_CODES.search(item)
        and not geo._TITLE_NON_EU_COUNTRY.search(item)
    )


def _drop_work_mode_pieces(title: str) -> str:
    """A work mode anywhere after the first separator (HIR-770): a whole piece in the middle
    ("Senior Full-Stack AI Engineer — Hybrid (3 days) – Investment Tech", job 2747), or the
    first or last item of a comma list in a piece ("– Hybrid, Enterprise AI", job 1834;
    "| Enterprise AI, Hybrid", job 1764; a perk next to it, "Equity, Hybrid", goes too). The
    rest of the title stays as it is."""
    seps = [m for m in _SEPARATOR.finditer(title) if m.start() > 0]
    for i, m in enumerate(seps):
        end = seps[i + 1].start() if i + 1 < len(seps) else len(title)
        piece = title[m.end() : end]
        if _is_work_mode(piece):
            return (title[: m.start()] + title[end:]).strip()
        items = piece.split(",")
        if len(items) < 2:
            continue
        if _is_perk_or_mode(items[0]):
            items = items[1:]
        elif _is_perk_or_mode(items[-1]):
            items = items[:-1]
        else:
            continue
        return title[: m.end()] + ",".join(items).strip() + title[end:]
    return title


def _same_track(before: str, after: str) -> bool:
    """True when `family_of` puts both titles in the same career track (HIR-894)."""
    from app.ingest import family_of  # here: ingest imports titles

    return family_of(after) == family_of(before)


def _drop_colon_piece(title: str) -> str:
    """Cut a slogan, call-to-action or sales line after ":", only up to the next separator
    (HIR-894), so a real specialism after it ("AI Engineer: Deploy LLMs - Computer Vision")
    stays. Refuses any cut that changes the job's track (except `_BACKED`, HIR-998)."""
    for m in _COLON_SEP.finditer(title):
        head = title[: m.start()].rstrip()
        if len(head.split()) < 2:
            continue
        nxt = _COLON_PIECE_END.search(title, m.end())
        stop = nxt.start() if nxt else len(title)
        piece = title[m.end() : stop]
        if not (
            (
                (_SLOGAN.match(piece.strip()) or _COLON_LEAD.match(piece.strip()))
                and not _names_ai_alone(head, piece)
            )
            or _is_sales_tail(head, piece)
        ):
            continue
        candidate = (head + title[stop:]).rstrip()
        if _BACKED.match(piece.strip()) or _same_track(title, candidate):
            return candidate
    return title


def _drop_job_in(title: str) -> str:
    """Cut ". Job in Hamburg German Careers" / "| Job in Berlin" up to the next separator
    (HIR-894), so a specialism after it ("AI Engineer | Job in Berlin | Computer Vision")
    stays, while "Job in Hamburg German Careers" (no separator inside) still goes in full."""
    for m in _JOB_IN.finditer(title):
        if m.start() == 0 or not _PLACE_NAMES.match(title, m.end()):
            continue
        nxt = _SEPARATOR.search(title, m.end())
        stop = nxt.start() if nxt else len(title)
        candidate = (title[: m.start()].rstrip() + title[stop:]).rstrip()
        if _same_track(title, candidate):
            return candidate
    return title


def _strip_tail(title: str, keep_places: bool, company: str | None = None) -> str:
    while True:
        if not keep_places:
            moded = _drop_work_mode_pieces(title)
            if moded != title and _same_track(title, moded):
                title = moded
                continue
        for tail in (_NEW_TAIL, _EXP_TAIL):
            hit = tail.search(title)
            if hit and hit.start() > 0:
                candidate = title[: hit.start()].rstrip(_EDGE)
                if _same_track(title, candidate):
                    title = candidate
                    break
        else:
            hit = None
        if hit:
            continue
        if not keep_places:
            gendered = _strip_gender_tails(title)
            if gendered != title and _same_track(title, gendered):
                title = gendered
                continue
        colon_cut = _drop_colon_piece(title)
        if colon_cut != title:
            title = colon_cut
            continue
        if not keep_places:
            job_in_cut = _drop_job_in(title)
            if job_in_cut != title:
                title = job_in_cut
                continue
        remote = _REMOTE_TAIL.search(title)
        if remote and not keep_places:
            candidate = title[: remote.start(1)]
            if _same_track(title, candidate):
                title = candidate
                continue
        mode_tail = _MODE_PLACE_TAIL.search(title)
        if mode_tail and not keep_places and _is_place_or_mode(mode_tail[1]):
            candidate = title[: mode_tail.start(1)]
            if _same_track(title, candidate):
                title = candidate
                continue
        perk = _PERK_TAIL.search(title)
        if perk and _HAS_JOB_NOUN.search(title[: perk.start()]):
            candidate = title[: perk.start()].rstrip(_EDGE)
            if _same_track(title, candidate):
                title = candidate
                continue
        est = _EST_TAIL.search(title)
        if est and _HAS_JOB_NOUN.search(title[: est.start()]):
            candidate = _drop_glued_company(title[: est.start()].rstrip(_EDGE), company)
            if _same_track(title, candidate):
                title = candidate
                continue
        at = _AT_PLACE.search(title)
        # The word before the comma is the city, the piece after it a state or country:
        # "at Services LLC Seattle, WA".
        if (
            at
            and at.start() > 0
            and not keep_places
            and _ends_in_place(at[2])
            and any(_ends_in_place(" ".join(at[1].split()[-k:])) for k in (1, 2, 3))
        ):
            candidate = title[: at.start()].rstrip()
            if _same_track(title, candidate):
                title = candidate
                continue
        inp = _IN_PLACE.search(title)
        if (
            inp
            and inp.start() > 0
            and not keep_places
            and (_ends_in_place(inp[1]) or _is_hours_or_mode(inp[1]))
        ):
            candidate = title[: inp.start()].rstrip()
            if _same_track(title, candidate):
                title = candidate
                continue
        at_tail = _AT_TAIL.search(title)
        if at_tail and at_tail.start() > 0 and _is_company(at_tail[1], company):
            candidate = title[: at_tail.start()].rstrip()
            if _same_track(title, candidate):
                title = candidate
                continue
        paren = re.search(r"\s*(?:\(([^()]*)\)|\[([^\[\]]*)\])\s*$", title)
        if paren and paren.start() > 0:
            inner = paren[1] if paren[1] is not None else paren[2]
            if (
                not re.fullmatch(_GENDER, inner.strip(), re.I)
                and _is_junk(inner, keep_places)
                and not (_slogan_or_list(inner) and _names_ai_alone(title[: paren.start()], inner))
            ):
                candidate = title[: paren.start()].rstrip()
                if _same_track(title, candidate):
                    title = candidate
                    continue
        last = None
        for m in _SEPARATOR.finditer(title):
            if m.start() > 0:
                last = m
        if last is not None:
            head = title[: last.start()].rstrip()
            tail = title[last.end() :]
            tail_stripped = tail.strip()
            if (
                (
                    _is_junk(tail, keep_places)
                    and not (_slogan_or_list(tail) and _names_ai_alone(head, tail))
                )
                or _is_company(tail, company)
                or _is_sales_tail(head, tail)
                or (
                    not keep_places and _LA_ML_CLOUD.match(tail_stripped) and _NAMES_AI.search(head)
                )
                or (
                    not keep_places
                    and _MODE_FOR_FIELD.match(tail_stripped)
                    and _NAMES_AI.search(head)
                )
                or (last[0].strip() == ":" and _CODE_ONLY.match(tail_stripped))
                or ("·" in last[0] and _DOT_TAIL.match(tail_stripped))
            ) and (_BACKED.match(tail_stripped) or _same_track(title, head)):
                title = head
                continue
        # A trailing ", <place>" (HIR-592). Commas also start real subtitles
        # ("Research Scientist, Post-Training"), so only a named place goes.
        comma = re.search(r",\s*([^,]+)$", title)
        if comma and comma.start() > 0 and not keep_places and _ends_in_place(comma[1]):
            candidate = _drop_glued_place(title[: comma.start()].rstrip())
            if _same_track(title, candidate):
                title = candidate
                continue
        return title


def _drop_glued_place(title: str) -> str:
    """The city of a "<City>, <Country>" pair, left glued to the title once the country went
    ("AI Engineer Berlin, Germany", HIR-720 job 2138). Only right before that comma, and only
    when at least two words of title stay."""
    words = title.split()
    for k in (3, 2, 1):
        piece = " ".join(words[-k:])
        # never into a bracket: "(Summer 2027) Amsterdam" keeps its "2027)" (HIR-742)
        if len(words) - k >= 2 and not re.search(r"[()]", piece) and _ends_in_place(piece):
            return " ".join(words[:-k])
    return title


def clean_title(
    title: str | None, keep_places: bool = False, company: str | None = None
) -> str | None:
    """The job title without the scraped junk around it. Pure; see the module docstring.

    keep_places keeps trailing places and work modes; everything else is still removed.
    One pass can uncover more junk (a closed bracket that turns out empty), so the passes
    repeat until nothing changes. company, the stored employer, lets a trailing " - <that
    company>" go. So does another name of it (_other_names)."""
    if not title:
        return title
    t = _tidy_spaces(title)
    # The longer names first: the stored "Slalom" would cut the pay after "Slalom Consulting"
    # and leave the name.
    names = (*_other_names(t, company), company)
    for _ in range(5):
        once = t
        for name in names:
            once = _clean_once(once, keep_places, name)
        if once == t:
            break
        t = once
    # "Ai Engineer" is "AI Engineer" (HIR-742, jobs 3807 and 3806).
    return re.sub(r"\bAi\b", "AI", _normal_capitals(t))


def _clean_once(original: str, keep_places: bool, company: str | None = None) -> str:
    t = " ".join(_EMOJI.sub(" ", original).split())
    label = _LABEL.match(t)
    if label:
        t = t[label.end() :]
        inner = _QUOTED.match(t)
        t = _GENDER_TAIL.sub("", inner[1] if inner else t).strip()
    lead = _AGO_LEAD.match(t)
    if lead:
        t = t[lead.end() :]
    elif _AGO_TAIL.search(t):
        t = _cut_at_employer(t, company)
    t = _WORD.sub("", t)
    t = _NEED.sub("", t)
    quoted = _QUOTED.match(t)
    if quoted:
        t = quoted[1].strip()
    t = _OPENS_TAB.sub("", t)
    m = _SEMI_GENDER.search(t)
    if m:
        # What follows the marker is the board's category list ("; System Engineering/Admin,
        # Anwendungsentwicklung, …") unless it is one piece with no comma: then it is the
        # role's own subtitle ("; ML Engineering & MLOps", HIR-702 job 138) and stays.
        rest = m[2].strip(" ;")
        t = t[: m.start()] + f" ({re.sub(r'\s+', '', m[1]) if '/' in m[1] else m[1]})"
        if _is_subtitle(rest):
            t += f" - {rest}"
        t = _restore_lost_open(t)
    elif _SEMI_THREE.match(t):
        three = _SEMI_THREE.match(t)
        t = f"{three[1]} ({three[2]}) - {three[3].strip()}"
    elif ";" in t and t.count(")") > t.count("("):
        # "Machine Learning Engineer ; Manager, Ic)" (job 1556): the ";" was the "(".
        t = _restore_lost_open(t)
    else:
        semi = _SEMI_PAREN.match(t)
        if semi and len(semi[2].split()) <= 4:
            inner = semi[2].strip()
            # "(all identities)" lost its "(all" as one ";" (job 289): put the "all" back.
            if _LOST_ALL.fullmatch(inner):
                inner = f"all {inner}"
            t = f"{semi[1]} ({inner})"
    t = _ARBEITNOW.sub("", t)
    t = _LEADING_NUMBER.sub("", t)
    t = _LEADING_REQ.sub("", t)
    t = _NSL.sub("", t)
    t = _VACATURE.sub("", t)
    t = _HIRING.sub("", t)
    t = _IS_HIRING.sub("", t)
    t = _BADGE.sub(" ", t).strip()
    lead_bracket = _LEAD_BRACKET.match(t)
    if (
        lead_bracket
        and not re.fullmatch(_GENDER, lead_bracket[1].strip(), re.I)
        and _is_junk(lead_bracket[1], keep_places)
    ):
        rest = t[lead_bracket.end() :].strip()
        if len(rest) >= 3 and _same_track(t, rest):
            t = rest
    t = _START_DATE.sub("", t)
    t = _MODE_CODE.sub(r"\1", t)
    if not keep_places:
        t = _LEAD_MODE.sub("", t)
    prefix = _COMPANY_PREFIX.match(t)
    if prefix and _is_company(prefix[1], company):
        t = prefix[2]
    t = _JOB_ID.sub("", t)
    rd = _REGULAR_RD.search(t)
    if rd and rd.start() > 0:
        t = _USDS.sub("", _drop_glued_place(t[: rd.start()]))
    t = _LOCAL_ONLY.sub("", t) or t
    t = _drop_via_ats(t, company, keep_places)
    money = _MONEY.search(t)
    if money and money.start() > 0:
        had_balanced_sq = t.count("[") == t.count("]")
        t = _drop_glued_company(t[: money.start()], company)
        if had_balanced_sq and t.count("[") > t.count("]"):
            t = t.rstrip(_EDGE) + "]"
    t = _strip_edges(t)
    t = _drop_hir1225(t, keep_places)
    t = _strip_tail(_drop_skill_pipes(t), keep_places, company)
    t = _drop_hir1129(t, keep_places, company)
    if _USDS_UNIT.search(company or ""):
        t = _USDS.sub("", t)
    t = _drop_short_employer(t, company)
    t = _TRAILING_ID.sub("", t)
    t = _strip_edges(t)
    t = _DASH_NO_SPACE.sub(" - ", t)
    if t.count("(") > t.count(")"):
        t = _OPEN_LEVEL.sub(r"(\1) ", t, count=1) if _OPEN_LEVEL.match(t) else t + ")"
    t = " ".join(t.split())
    return t if len(t) >= 3 else original


# HIR-1129 ---------------------------------------------------------------------------------
# ", End-to-End Product Impact" (job 4497) and "Generative AI at Global Scale" (job 4484). The
# exact wordings: "Growth & Customer Impact" and "Generative Models at Scale" name the work.
_END_SLOGAN = re.compile(
    r"\s*,\s*end[\s-]to[\s-]end\s+product\s+impact$|\s+at\s+global\s+scale$", re.I
)
# A slogan with no separator, right after a job noun and its level: "Engineer II Build AI That
# Scales" (job 4465), "AI Engineer  Agentic Ad-Tech Startup" (job 4477).
_GLUED_SLOGAN = re.compile(
    r"(?<=\w)\s+(?:build\s+(?:\w+\s+){1,2}that\s+\w+"
    r"|(?:agentic\s+|ai\s+)?(?:fin|health|insur|ad|ed|prop|legal|bio|med)[\s-]?tech\s+start-?up)$",
    re.I,
)
_JOB_NOUN_LEVEL_END = re.compile(r"\b" + _JOB_NOUN + r"(?:\s+(?:I{1,3}|IV|V|\d))?$", re.I)
# "B2B Sales / 1708" (job 1818): a request number, not a year ("/ 2027").
_SLASH_NUMBER = re.compile(r"\s+/\s+(?!20\d\d$)\d{4,}$")
# ", UK (AI Connectivity)" (job 4519): the piece between a comma and the closing bracket.
_COMMA_BEFORE_PAREN = re.compile(r"\s*,\s*([^,()]+?)\s*(\([^()]+\))$")
# ", Hamburg location" (job 4532).
_PLACE_LOCATION = re.compile(r"\s*,\s*([^,]+?)\s+location$", re.I)
# ": Real-Time Model Routing Remote" (job 4545), ": Data Pipelines & RAG Amsterdam" (job 2741).
# A joining word before the place means the place belongs to the phrase ("Cloud & Remote").
_JOINS = re.compile(r"(?:[&,/+-]|\b(?:and|or|und|oder|in|from|for|to|of|the|at|near|with))$", re.I)
# "Python, Remote" (job 2735).
_COMMA_REMOTE = re.compile(r"\s*,\s*(?:fully\s+)?remote$", re.I)
_ONE_AI_SLASH = re.compile(r"\b(AI|ML)/ (?=(?:AI|ML)\b)")


def _drop_bracket_skills(t: str) -> str:
    """ "Advanced Machine Learning Engineer (PyTorch, TensorFlow, Snowflake, Databricks & Python
    MLOps)" (job 4464) → the title in front. Four or more items closed by "&", each a skill or
    two skills side by side; only when the title in front names AI itself and no item is a
    specialism (HIR-1079: "(Computer Vision, NLP, Deep Learning & Reinforcement Learning)"
    stays)."""
    m = re.search(r"\s*\(([^()]*,[^()]*&[^(),&]*)\)$", t)
    if not m or not (_HAS_JOB_NOUN.search(t[: m.start()]) and _NAMES_AI.search(t[: m.start()])):
        return t
    items = [i.strip() for i in re.split(r"[,&]", m[1])]
    if (
        len(items) >= 4
        and not any(_is_specialism(i) for i in items)
        and all(_is_skill(i) or all(map(_is_skill, i.split())) for i in items)
    ):
        return t[: m.start()]
    return t


_DOMAIN_TAIL_WORDS = frozenset(
    {
        "agent",
        "analytics",
        "cloud",
        "commerce",
        "compute",
        "core",
        "credit",
        "data",
        "design",
        "energy",
        "finance",
        "graph",
        "growth",
        "health",
        "infra",
        "legal",
        "market",
        "media",
        "mobile",
        "mobility",
        "model",
        "network",
        "payments",
        "platform",
        "product",
        "research",
        "risk",
        "robotics",
        "safety",
        "sales",
        "scale",
        "search",
        "security",
        "service",
        "storage",
        "support",
        "systems",
        "trade",
        "trust",
        "vision",
        "voice",
    }
)


def _drop_cut_employer(t: str, company: str | None) -> str:
    """ "… | Amp" for the stored "AmperaTech AI" (job 4464): a board cut the employer's name
    off after "|". Three or more letters that start the name and stop inside its first word.
    HIR-928: a real domain/team word ("| Data" at Databricks, "| Health" at HealthTap) or a
    CamelCase word boundary is not a cut-off employer name."""
    m = re.search(r"\s*\|\s*(\w{3,})$", t)
    first = (company or "").split()[:1]
    if (
        m
        and m.start() > 0
        and first
        and len(m[1]) < len(first[0])
        and first[0].startswith(m[1])
        and not first[0][len(m[1])].isupper()
        and m[1].lower() not in _DOMAIN_TAIL_WORDS
    ):
        return t[: m.start()]
    return t


def _drop_colon_place(t: str) -> str:
    """A place or "Remote" glued to the end of a ":" phrase; two words of the phrase stay."""
    head, colon, phrase = t.rpartition(": ")
    if not colon or not _HAS_JOB_NOUN.search(head):
        return t
    words = phrase.split()
    for k in (3, 2, 1):
        rest, last = " ".join(words[:-k]), " ".join(words[-k:])
        if (
            len(words) - k >= 2
            and not _JOINS.search(rest)
            and (last.lower() == "remote" or _ends_in_place(last))
        ):
            return head + colon + rest
    return t


def _drop_hir1129(t: str, keep_places: bool, company: str | None) -> str:
    """The shapes of HIR-1129 that the piece-by-piece rules of `_strip_tail` cannot see."""
    t = _ONE_AI_SLASH.sub(r"\1/", t)
    t = _drop_bracket_skills(_drop_cut_employer(t, company))
    t = _SLASH_NUMBER.sub("", t)
    slogan = _END_SLOGAN.search(t)
    if slogan and _HAS_JOB_NOUN.search(t[: slogan.start()]) and _same_track(t, t[: slogan.start()]):
        t = t[: slogan.start()]
    glued = _GLUED_SLOGAN.search(t)
    if glued:
        head = t[: glued.start()]
        if _JOB_NOUN_LEVEL_END.search(head) and _NAMES_AI.search(head) and _same_track(t, head):
            t = head
    if keep_places:
        return t
    place = _COMMA_BEFORE_PAREN.search(t)
    if place and place.start() > 0 and _ends_in_place(place[1]):
        t = f"{t[: place.start()]} {place[2]}"
    located = _PLACE_LOCATION.search(t)
    if located and located.start() > 0 and _ends_in_place(located[1]):
        t = t[: located.start()]
    remote = _COMMA_REMOTE.search(t)
    if remote and remote.start() > 0:
        t = t[: remote.start()]
    return _drop_colon_place(t)


# HIR-1225 ---------------------------------------------------------------------------------
# "(PST Candidates Only)" (job 4591): who may apply, by time zone. The "only" is about the zone,
# so `_placed` does not read it as tying the job to a country the title names.
_ZONE_ONLY = re.compile(r"\s*\((?:[PECM][SD]?T|CES?T)\s+candidates\s+only\)", re.I)
# ", need locals only" (job 3945), "With ROPES ASSESSMENT REQUIRED" (job 1640) and the German
# "… gesucht" ("wanted", job 4622): conditions and the ad's own word, at the end only.
_CONDITION_TAIL = re.compile(
    r"\s*,\s*(?:need\s+)?locals\s+only$"
    r"|\s+with\s+\w+\s+assessment\s+required$"
    r"|(?<=[\w)])\s+(?:dringend\s+)?gesucht\s*!?$",
    re.I,
)
# "Location : Boston MA or Charlotte" (job 4579). The label needs its colon: "Location
# Intelligence" is a field. What follows the place, after a separator or in a bracket, stays.
_LOCATION_LABEL = re.compile(r"\s*[,|–—-]?\s+location\s*:\s*(?=\S)", re.I)
_PIECE_END = re.compile(_SEPARATOR.pattern + r"|\s*[(\[]")


def _drop_labelled_place(t: str) -> str:
    """ "Data Scientist Location: Berlin (m/w/d)" → "Data Scientist (m/w/d)". Only the label and
    the piece right after it go, and only when that piece names a place and nothing but places
    and work modes ("Location: Intelligence Platform" stays)."""
    label = _LOCATION_LABEL.search(t)
    if not label or not _HAS_JOB_NOUN.search(t[: label.start()]):
        return t
    end = _PIECE_END.search(t, label.end())
    stop = end.start() if end else len(t)
    if not _ends_in_place(t[label.end() : stop]):
        return t
    return t[: label.start()] + t[stop:]


def _drop_hir1225(t: str, keep_places: bool) -> str:
    """Conditions for applying, "gesucht", and a labelled location after a job title."""
    for tail in (_ZONE_ONLY, _CONDITION_TAIL):
        m = tail.search(t)
        if m and _HAS_JOB_NOUN.search(t[: m.start()]):
            t = (t[: m.start()] + t[m.end() :]).strip()
    return t if keep_places else _drop_labelled_place(t)


def _cut_at_employer(t: str, company: str | None) -> str:
    """A scrape row ending in "a day ago": the board wrote the employer, its place and its
    categories after the title ("Machine Learning Engineer, Memory Epic Games London,…", HIR-720
    job 3705). The title ends where the stored employer's name starts (spaces and case aside;
    "IMC" also cuts "IMC Trading"). Without a stored employer, or when its name is not there
    after the first two words, nothing is cut here."""
    words = _company_words(company or "").split()
    if not words:
        return t
    name = re.compile(r"(?<!\w)" + r"\s*".join(re.escape(w) for w in words) + r"(?!\w)", re.I)
    for m in name.finditer(t):
        if len(t[: m.start()].split()) >= 2:
            return t[: m.start()].rstrip(" ,-–—|·")
    return t


# Words a title written in capitals keeps in capitals, and the spelling of those that are
# neither all capitals nor ordinary words (HIR-720).
_KEEP_CAPS = frozenset(
    "AI ML LLM NLP NLU CV RAG KI IT BI QA UX UI SRE VP GPU CUDA SQL ETL API AWS GCP HR US UK EU"
    " USA DACH B2B B2C R&D II III IV CTO CEO MLE AR VR XR".split()
)
_SPELLED = {
    "LLMS": "LLMs",
    "APIS": "APIs",
    "GENAI": "GenAI",
    "MLOPS": "MLOps",
    "LLMOPS": "LLMOps",
    "DEVOPS": "DevOps",
    "SAAS": "SaaS",
    "AIOPS": "AIOps",
    "FINTECH": "FinTech",
}
_SMALL = {"and", "or", "of", "the", "for", "in", "with", "to", "at", "on", "a", "an", "und", "für"}


def _normal_capitals(t: str) -> str:
    """A title written all in capitals ("JUNIOR AI / CLOUD ENGINEER (M/F/D)") in ordinary
    capitals: each word capitalised, small joining words in lower case, the gender marker in
    lower case, and acronyms (AI, ML, LLM, NLP, …) as they are written. Only a title with no
    lower-case letter at all and at least two words of four letters or more; any other
    title is returned as it is."""
    if re.search(r"[a-zäöüß]", t) or len(re.findall(r"[A-ZÄÖÜ]{4,}", t)) < 2:
        return t
    t = re.sub(r"\(\s*(" + _GENDER + r")\s*\)", lambda m: "(" + m[1].lower() + ")", t, flags=re.I)
    out = []
    for i, word in enumerate(t.split(" ")):
        out.append(
            re.sub(
                r"[A-ZÄÖÜ][A-ZÄÖÜ&0-9]*",
                lambda m: _word_case(m[0], first=i == 0 and m.start() == 0),
                word,
            )
        )
    return " ".join(out)


def _word_case(w: str, first: bool) -> str:
    if w in _KEEP_CAPS:
        return w
    if w in _SPELLED:
        return _SPELLED[w]
    low = w.lower()
    if low in _SMALL and not first:
        return low
    return w[0] + w[1:].lower()


def _drop_glued_company(t: str, company: str | None) -> str:
    """Before a salary, a board writes the employer straight after the title with no separator
    ("Machine Learning Engineer Flohealth Est. £125,000", HIR-702 job 2737). Only there, and
    only the stored employer's name (spaces and case aside), goes; elsewhere a company glued to
    the end stays (see the module docstring)."""
    want = _company_words(company or "").replace(" ", "")
    words = t.split()
    if not want:
        return t
    for k in (1, 2, 3):
        if k < len(words) and re.sub(r"\W", "", "".join(words[-k:]).lower()) == want:
            return " ".join(words[:-k])
    return t


# HIR-990 ----------------------------------------------------------------------------------
# A SmartRecruiters job page's headline: "<Employer> <title> | SmartRecruiters" (SAP's job
# 1086: "SAP IT Business Systeme Senior AI Scientist (f/m/d) … | SmartRecruiters"). The
# employer is the one the link names, written there without spaces (`SAPITBusinessSysteme`).
# HIR-1074: some SmartRecruiters company slugs carry trailing digits (`Ubisoft2`,
# `SopraSteria1`, `AECOM2`) that do not appear in the headline's employer prefix.
_SMARTRECRUITERS_LINK = re.compile(
    r"^https?://(?:jobs|careers)\.smartrecruiters\.com/(?P<employer>[^/?#]+)/", re.I
)
_SMARTRECRUITERS_TAIL = re.compile(r"\s*\|\s*SmartRecruiters\s*$", re.I)
_TRAILING_DIGITS = re.compile(r"\d+$")


def _squashed(s: str) -> str:
    return re.sub(r"[\W_]", "", s).casefold()


def _drop_smartrecruiters_headline(title: str, urls: Sequence[str | None]) -> str:
    """A SmartRecruiters link's page headline → the job title (HIR-990, HIR-1074). Only a
    title ending in "| SmartRecruiters", from a posting with a SmartRecruiters link, changes:
    the tail goes, and so do the words in front that spell the employer the link names
    (spaces, punctuation and case aside; exact slug match first, then with trailing digits
    dropped from the link slug when at least three characters remain). Any other title is
    returned as it is."""
    employers = {
        s
        for u in urls
        if u and (m := _SMARTRECRUITERS_LINK.match(u)) and (s := _squashed(m["employer"]))
    }
    tail = _SMARTRECRUITERS_TAIL.search(title)
    if not employers or not tail:
        return title
    words = title[: tail.start()].split()
    for k in range(1, len(words)):
        if _squashed("".join(words[:k])) in employers:
            return " ".join(words[k:])
    trimmed = {
        base
        for emp in employers
        if (base := _TRAILING_DIGITS.sub("", emp)) != emp and len(base) >= 3
    }
    if trimmed:
        for k in range(1, len(words)):
            if _squashed("".join(words[:k])) in trimmed:
                return " ".join(words[k:])
    return " ".join(words) or title


def _placed(
    location_raw: str | None, title: str | None, text: str | None, urls: Sequence[str | None]
) -> tuple:
    """Everything the place rules read from a title, for one posting, under each of its
    links (the place rules read a link too, as ingest does: JobLeads' town in it, HIR-807)."""
    return (
        tuple(tuple(geo.places_of(location_raw, title, text, u)) for u in urls),
        geo.is_remote_eu(location_raw, title, text),
        geo.title_restricts_to_non_eu(_ZONE_ONLY.sub("", title or "")),
        geo.text_ties_to_non_eu(title, text),
    )


def stored_title(
    location_raw: str | None,
    title: str | None,
    text: str | None,
    company: str | None = None,
    urls: Sequence[str | None] | None = None,
) -> str | None:
    """The title to store for a posting: `clean_title`, unless that would change where the
    place rules put the posting; then the least tidying that does not.

    urls are the posting's links: the place rules read them as ingest does, so a "(Remote)"
    whose city the link names ("…-remote--los-angeles-…", HIR-807 job 4142) can go. With
    none, the posting is placed as if it had no link.

    Where the posting is placed is worked out only when tidying changes the title (HIR-720):
    it reads the whole posting text, and doing it for every stored title, most of them
    already clean, is what made the title repair outlast the repair workflow's time limit."""
    if not title:
        return title
    links = list(urls or []) or [None]
    # A repost board's row whose posting text gives the title it glued the employer onto.
    source = _title_from_text(_drop_smartrecruiters_headline(title, links), text)
    before = None
    for keep_places in (False, True):
        candidate = clean_title(source, keep_places=keep_places, company=company)
        if candidate == title:
            return candidate
        if before is None:
            before = _placed(location_raw, title, text, links)
        if _placed(location_raw, candidate, text, links) == before:
            return candidate
    return _tidy_spaces(title)
