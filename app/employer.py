"""Which company a posting is for: the employer, not the site or recruiter that reposted it (HIR-539).

The company a source hands us is often not the employer. A job board or a recruiter that
reposts a role puts its own name there ("SportsTechJobs" for a Flo Health role, "Loomans &
Matz" for a KPMG one, "wehrtyou" for Hudson River Trading postings that link to
hudsonrivertrading.com); a feed puts a URL slug ("Vinteden" for Vinted, "gitlab"); a
careers export leaves a number in front ("020 Cisco Systems, Inc.") or a space behind
("Deliveroo "). Candidates then cannot see who is hiring, and dedup, which matches on
company first, cannot see that two copies are the same job.

Does: `employer_of(company, text, url)` gives the name to store.
  1. Tidy the name (`clean_name`): spaces trimmed and collapsed, a leading number of two or
     more digits dropped, a trailing "Careers" / "Jobs" / "Karriere" dropped, a feed's
     "(old)" tail dropped ("Adobe (old)"), a head-office address dropped with the legal form
     before it ("aconium GmbH Hauptsitz Berlin" → "aconium"), and the few employers known
     under two names written one way (DISPLAY_ALIASES).
  2. If the name is a known reposting site or recruiter (REPOSTERS), read the employer off
     the posting: first the link's site name when the text spells it out
     ("hudsonrivertrading.com" and "Hudson River Trading"), then the phrases a posting uses
     to name its employer ("Capgemini is seeking", "on behalf of KPMG", "Join Melotech",
     "About Market Muse"). The name that most of those phrases agree on wins.
  3. Otherwise, if the name looks like a slug (one word, all lower case or only its first
     letter capital), take its spelling from the posting text ("Tomtom" → "TomTom",
     "Vinteden" → "Vinted"), also when a board glued a word onto it ("doordashusa" →
     "DoorDash", "Artefactlinkedin" → "Artefact", HIR-721). A board's code that is the
     employer's name with a word glued on, which the posting's employer phrases name, becomes
     that name ("gleanwork" → "Glean", "q2ebanking" → "Q2", HIR-780).
  4. A number the posting writes in front of the name is kept, though step 1 drops a feed's
     ("Treasury Systems" in a posting saying "Company: 360 Treasury Systems AG" → "360
     Treasury Systems", HIR-780).

  A department a company posts under on its own careers site (DEPARTMENT_OF: "Ent Digital
  Experience" on careers.unitedhealthgroup.com) becomes the company's name, HIR-721.

  A name that only says the employer is not named ("Confidential", CONFIDENTIAL) is read
  off the posting the same way; when the posting names none either, it is stored as
  "Unnamed client" (HIR-601).

  A product name a company posts under (PRODUCT_OF: "Kimchi") becomes the company's name
  when the posting names that company ("Made by Cast AI"), HIR-703.

  A name a job board put on another employer's posting (BORROWED_NAMES: "The Roar") becomes
  the employer the posting opens with ("Dialogue AI is seeking"), HIR-1128.

  `shown_names(spellings, texts)` picks the name shown for an employer stored under
  several spellings that `name_key` counts as one ("REPLY", "Reply", "Reply Group";
  "Databricks, Inc."; "Adobe Systems" beside "Adobe"), from how its own postings write it;
  app/ingest.py gives a new posting that name, and scripts/fix_employer_names.py gives it
  to the stored jobs (HIR-703, HIR-721).

  A reposter whose posting names no employer is stored as "via <reposter>" (HIR-590): it
  is not the one hiring, and the mark says where the posting came from. A name already
  marked that way is read again as the reposter, so a later run can still find the employer.
  A poster not on that list whose own posting says it fills the role for a client it does
  not name ("I'm working with a … integrator … They're looking for", "Our client is seeking
  a …", _CLIENT_CUES) is marked the same way, under the name its posting calls it by
  ("People Hive HR Consultancies LLC" → "via People Hive"), HIR-775. HIR-804 added the
  wordings "is sought for a growing team", "are engaged on the search for a", "Our client is"
  under an "About the company" heading, and the German "Unser Klient / Mandant ist"; and a
  reposter's posting that names a recruiter hiring for an unnamed client is marked "via" that
  recruiter, never shown with it as the employer. HIR-811 added the wordings of about 45 more
  recruiters: the hire beside the partner ("is partnering with a … startup to recruit a"), the
  client described between commas ("Our client, a leading global hedge fund, is looking for
  an"), "This role is with one of our client companies", and the German "Für unseren Mandanten
  … suchen wir" and "Über unseren Mandanten".
  HIR-936 added the sentence UK law has a recruiter write ("is acting as an Employment Agency
  in relation to this vacancy"), "presented by a recruiting partner" and the heading
  "Anonymised job description". A site that also hires for itself (ALSO_HIRES) is read as a
  reposter only on a posting that never writes its name.
  HIR-997 added "Für unseren Kunden besetzen wir … Position", "At Enigma, we specialize in …
  recruitment", and a name a feed clipped, put back from the posting's LinkedIn link
  (CLIPPED_IN_LINK: "AI" for "DeepRec.ai").
  HIR-893 narrowed two of those wordings, which also caught a direct employer: the hire
  beside the partner now needs a company after "with" and a hire that is not "we"'s ("We're
  working with a modern tech stack and are looking for", "… to join us"); and the Employment
  Agency sentence counts only when it is said by a name that starts like the poster's,
  never by "any agency that" or "no third party" (_SAYS_IT_IS_THE_AGENCY).
  HIR-1224 added "Client: To Be Discussed Later", "Engineer sought by a … company", and "Für
  unseren Kunden suchen wir" beside "Übernahmechancen bei unserem Kunden".

Does NOT: call a model, fetch anything, or write to the database (`renames` is a pure read,
HIR-795). Nor does it decide whether a posting is stored: the agency screen in app/ingest.py
does that, on the name as the source gave it.

Add a name to REPOSTERS only from a stored job actually seen with it: a real employer put
there would have its name replaced by whatever its posting happens to mention.
"""

import json
import re
import sqlite3
import urllib.parse
from collections import Counter, defaultdict
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from app import dedup, geo

# Job boards, reposting sites and recruiters seen stored as the employer, as
# dedup.company_key gives them (case, spaces, punctuation and legal forms gone). From
# HIR-539 and the data-quality audit of 2026-12-02. company_key drops a leading "the", so
# "The Briefed" is "briefed".
REPOSTERS = frozenset(
    (
        "loomansmatz",
        "primetime",
        "latentroles",
        "sportstechjobs",
        "talantir",
        "briefed",
        "developerrolefinder",
        "abundantcode",
        "energyjobline",
        "energyjoblinezr",
        "wehrtyou",
        "tradermath",
        "gohiring",
        "savvy",
        "linkedin",
    )
) | frozenset(
    dedup.company_key(n)
    for n in (
        # The data-quality audit of 2026-12-03 (HIR-590), as the names were stored.
        "Jobot",
        "Turing",
        "Tenth Revolution Group",
        "Hawksworth",
        "Digital Waffle",
        "Care IT Services",
        # The data-quality audit of 2026-12-04 (HIR-623): job boards the employer cleanup's dry
        # run read as the employer ("Wehrtyou" → "Arbeitnow"), or that a "Careers" tail hid.
        "Arbeitnow",
        "All European Careers",
        "All European",
        # The data-quality audit of 2026-12-04 (HIR-600, folded into HIR-601): job boards and
        # reposting sites stored as the employer, each seen on stored jobs.
        "eFinancialCareers",
        "FDE Times",
        "Talent.com",
        "Jobster",
        "ContentBuffer",
        "Sptix AI LLP",
        "Venturefizz Product Management Community",
        # The data-quality audit of 2026-12-03 (HIR-600): the rest of its list, each checked
        # against its stored job (Jobgether 2093/1999/2139, Xcede 2136, Free resume 933,
        # LinkedIn Job Wrapping 1932/1844, JoinStartup 2185, Jobtome 1556, Call For Referral
        # 1678, MaziCTools 2104). Braintrust is left out: its job (2807) is no longer stored,
        # and Braintrust is also a real AI company that posts its own roles.
        "Jobgether",
        "Xcede",
        "Free resume",
        "LinkedIn Job Wrapping",
        "JoinStartup",
        "Jobtome",
        "Call For Referral",
        "MaziCTools",
        # The data-quality audit of 2026-12-07 (HIR-687): Dutch and UK job boards stored as
        # the employer, each checked against its stored job (Vacaturebank 3475/1766, Jooble
        # 3472, Datacareers 3468).
        "Vacaturebank",
        "Jooble",
        "Datacareers",
        # The employer clean-up's dry run of 2026-12-08 (HIR-703): a job board for women in
        # tech, stored as "Tech Ladies, Inc." (2593) and "Tech Ladies®" (3527) on postings
        # that say "TikTok USDS Joint Venture LLC is seeking".
        "Tech Ladies",
        # The data-quality audit of 2026-12-09 (HIR-623), each checked against its stored job:
        # a board stored on a Caspar Health posting (289), a Dutch recruiter whose posting
        # says "Solliciteer direct via Will Werk" (3706), and a UK contract recruiter whose
        # posting is signed by its "Senior Delivery Consultant" (3703).
        "Aimlroles",
        "Will Werk",
        "Vallum",
        # The data-quality audit of 2026-12-10 (HIR-745), each checked against its stored
        # job: a Berlin recruiter whose posting never names its client, "This start-up"
        # (3791); a Dutch recruiter (3807, "CareerValue B.V."); a staffing firm stored as
        # "TEKsystems c/o Allegis Group" whose posting says "TEKsystems Global Services is
        # seeking" for an unnamed client (3746); and a recruiter whose posting says "We
        # recruit on behalf of our clients" (3727, and 2756 stored as "Pragmatike").
        "Few&Far",
        "CareerValue",
        "TEKsystems",
        "TEKsystems c/o Allegis Group",
        "TEKsystems Global Services",
        "Pragmatike",
        # The data-quality audit of 2026-12-13 (HIR-780), each checked against its stored
        # job: a recruiter whose posting names its client, "Working @ Sonder Health" (4096),
        # and one whose posting never names it, "It's a growing, well-funded company" (4045).
        "Eleve Talent",
        "Saragossa",
        # The data-quality audit of 2026-12-14 (HIR-804): names a repost site stored as the
        # company on another employer's posting, each checked against its stored job:
        # "Nubeero Limited" on Airbnb's posting (4117) and "Praxis, Inc." on "Paylocity is
        # seeking" (4118), both on talents.vaia.com; "Bay Area Chronicle" on "Reddit seeks"
        # (4124), on jobleads.com.
        "Nubeero Limited",
        "Praxis, Inc.",
        "Bay Area Chronicle",
        # The data-quality audit of 2026-12-15 (HIR-811), each checked against its stored job:
        # recruiters on postings that never say they hire for a client ("A high-growth AI
        # startup in San Francisco is seeking", 4187; 1180 beside 2628; 2558 and 4011; 1918
        # beside 2833), a hiring platform reposting a client's role (1832), and a sorority's
        # name a board put on "Capital One is hiring" (4221).
        "Cross Border Talents",
        "DeepRec.ai",
        "DeepRec",  # as its own site's name spells it
        "Big Wave Digital",
        "Staffworx",
        "Hackajob",
        "Sigma Gamma Rho Sorority",
        # The data-quality audit of 2026-12-16 (HIR-936), each checked against its stored job:
        # recruiters on postings for a client they do not name (4289 "We're partnering with a
        # well-funded, high-growth AI startup"; 4343 "Join our client, a deeptech company";
        # 1007 and 3337 "Für unseren Kunden"; 1111 "Unser Kunde"; 3484 "is recruiting an ML
        # Engineer for a well-funded AI and robotics startup"; 1120 "for a big client", signed
        # by its "Recruiting Team"; 2740, signed by its "Executive Solutions Consultant"; 2979
        # "a Prop Trading Firm … They trade").
        # Named here rather than caught by those wordings, which a consultancy writes too.
        "Colossus Technologies Group",
        "Code Compass",
        "Red Commerce Schweiz",
        "Right Search",
        "Amadeus Fire",
        "Edison Smart",
        "wynwood tech",
        "Templeton & Partners",
        "Durlston Partners",
        # A site whose name a board put on Clay's posting (4291); see ALSO_HIRES.
        "AItoolnavio",
        # The data-quality audit of 2026-12-17 (HIR-997), each checked against its stored job:
        # recruiters whose posting never names the client (4374 "I'm working directly with the
        # founding team of a YC-backed AI startup"; 4392 "top-notch recruiting services";
        # 4453 and 4393, short board summaries that name only the agency), and a name a board
        # put on Docu Sketch's posting (4442; see ALSO_HIRES). "Enigma" and "YER" are not here:
        # other companies may carry so short a name, so their posting's own words decide.
        "HartleyCo",
        "Kyyba",
        "Huxley",
        "NES Fircroft",
        "Gleexa",
        # The data-quality audit of 2026-12-18 (HIR-1128), each checked against its stored job:
        # recruiters on postings for a client they do not name (4487 "please share resumes of
        # candidates who match the job description and cost", and 4489; 4540 "About the firm:
        # A London law firm").
        "Raag Solutions",
        "Picture More",
        # The data-quality audit of 2026-12-19 (HIR-1224), each checked against its stored job:
        # a job board on "Aristocrat is seeking" (4576), and recruiters on postings for a client
        # they do not name (4556 "Top-Tier Investment Management Firm … is seeking", which a
        # direct employer can write too; 4557 "A leading global investment firm is seeking",
        # which a board's summary of a direct employer's job says too; 4579; 4582 "Comments for
        # Suppliers"; 4591 "to join our client's technology engineering team").
        "GamblingCareers.com",
        "GamblingCareers",  # as its own site's name spells it
        "Social Capital Resources",
        "Selby Jennings",
        "E-Solutions, Inc.",
        "Business Needs Inc",
        "Tech Junction Ltd",
        # Follow-up to the 2026-12-19 audit (HIR-1232): IT staffing firms whose full postings
        # carry "Client: To Be Discussed Later" (1572, 1640, 2085, 3158; 2898) and whose short
        # board summaries write only the firm's name (3186, 3019, 3004, 2199, 1961, 1720;
        # 4300, 3731, 1968).
        "Robotics Technologies",
        "Ethereum Technologies",
    )
)

# Reposters that also hire for themselves (HIR-936): AItoolnavio's name stands on Clay's
# posting (4291), and on its own, which says "AItoolnavio … sucht" (2247). A posting that
# writes such a name keeps it as the employer. Gleexa (4442, HIR-997) is here to be safe:
# nothing seen says that it only reposts.
ALSO_HIRES = frozenset(("aitoolnavio", "gleexa"))

# Job sites that list other companies' jobs, as their link's site name (_site_label) and
# as dedup.company_key give them (HIR-845). A posting reached through one often names the
# site ("one of Built In's Best Places to Work", "rated 4.5 on Glassdoor"), so the site's
# name in the text is never taken as the employer. Only employer_in_text reads this: a
# posting stored under one of these names is not changed by it.
#
# Built In runs one site per city (builtinboston.com, builtinchicago.org) and its lists are
# per city ("Built In Boston's Best Places to Work"). The cities are a closed list, matched
# whole: a company whose name only starts with the same letters ("Built Intelligence",
# "Built Interiors") is an employer like any other.
_BUILT_IN_CITIES = (
    "austin",
    "boston",
    "chicago",
    "colorado",
    "la",
    "losangeles",
    "nyc",
    "newyork",
    "seattle",
    "sf",
    "sanfrancisco",
)
JOB_SITES = frozenset(
    (
        "builtin",
        *("builtin" + city for city in _BUILT_IN_CITIES),
        "glassdoor",
        "ziprecruiter",
        "indeed",
        "monster",
        "simplyhired",
        "dice",
        "wellfound",
        "welcometothejungle",
        "stepstone",
        "totaljobs",
        "jobleads",
        # HIR-1172: sites we collect from or that postings name ("Apply on Learn4Good").
        # Talent.com's link gives "talent", so "our Talent Acquisition team" on one of its
        # links is not the employer either.
        "learn4good",
        "jobrapido",
        "trabajo",
        "adzuna",
        "careerbuilder",
        "lensa",
        "talent",
        "talentcom",
    )
)

# A site's name as a posting writes it around the name: "Glassdoor's", "Indeed.com",
# "Trabajo.org" (HIR-1172).
_SITE_DRESS = re.compile(r"(?:['’]s|\.[a-z]{2,3}(?:\.[a-z]{2})?)$", re.IGNORECASE)


def _names_job_site(name: str) -> bool:
    """Whether a cue match is a job site (JOB_SITES), alone or joined to another name by
    "and" or "&" ("Glassdoor and Indeed"). The whole name must be the site's: "Cookie
    Monster" and "Built Intelligence" are not job sites (HIR-845). Pure."""
    return any(
        dedup.company_key(_SITE_DRESS.sub("", part)) in JOB_SITES for part in _JOINERS.split(name)
    )


# Names a recruiter puts where the employer goes when the client is not named (HIR-601):
# "Confidential" (3076, 2143, 1613), "confidential" (1549). As dedup.company_key gives them.
CONFIDENTIAL = frozenset(
    dedup.company_key(n)
    for n in (
        "Confidential",
        "Confidential Company",
        "Confidential Client",
        "Confidential Employer",
        "Vertraulich",
        "Undisclosed",
        "Undisclosed Client",
        "Undisclosed Company",
        "Anonymous",
        "Anonymous Company",
        "Unnamed client",
        # HIR-811: "Empresa Confidencial" (3821), and a description a board put where the
        # name goes, "Data & AI consultancy" (4259).
        "Empresa Confidencial",
        "Data & AI consultancy",
        # HIR-936: a careers system's test name, on "Expedia Group is hiring" (3961).
        "TEST BOARD",
    )
)
# A description with a head-count where the name goes ("IT / SAP Consulting Unternehmen, 1001
# bis 5000 Mitarbeiter", 3906, HIR-811): the employer is not named.
_HEADCOUNT_NAME = re.compile(r",\s*\d+\s+bis\s+\d+\s+Mitarbeiter$", re.IGNORECASE)

# What such a job is stored as when its posting names no employer either (HIR-601): it is
# shown as a client nobody named, not as a company called "Confidential".
UNNAMED = "Unnamed client"

# What a reposter whose posting names no employer is stored as (HIR-590): the posting stays
# findable, and the reposter is not shown as the one hiring.
VIA = "via "

# A recruiter that posts under its own name for a client it does not name (HIR-775). Each
# cue says that the poster is filling a role *for* a client: the client described, never
# named, and the hire going to that client. A company that only describes its own clients
# ("Our clients are Fortune 500 banks" at a consultancy, "we are working with a leading
# insurer to identify savings") is not caught: the cue needs the role to be the client's.
# Each phrasing from a stored job: 3941, 3971, 2561, 2814, 1748, 1194, 288.
# Who says it: "I'm", "We are", or the recruiter by name ("People Hive is"); the name is
# group "poster", the name the posting itself calls the recruiter by.
_SUBJECT = (
    r"(?:\b(?i:I'?m|I’m|I am|we'?re|we’re|we are)"
    r"|(?<![\w$€£])(?P<poster>[A-Z][\w&.'’-]*(?:[ \t]+[A-Z][\w&.'’-]*){0,4})[ \t]+is)"
)
# The client's own hire: "They're looking for an AI Systems Engineer", "to identify an AI/ML
# Engineer to join their", "They are looking for an experienced …".
_CLIENT_HIRES = (
    r"(?:\bthey(?:'re|’re| are)\s+(?:now\s+)?(?:looking|searching)\s+for\s+(?:an?|the)\b"
    r"|\bto\s+(?:identify|find|hire|recruit|appoint)\s+(?:an?|the)\s+[^.\n]{1,60}?\bto\s+join\s+(?:their|its)\b)"
)
# The parts of the HIR-811 wordings. Who works with the client, with "I've partnered" beside
# "I'm partnering"; a company described, never named; and the job the hire is for.
_POSTER = r"[A-Z][\w&.'’-]*(?:[ \t]+[A-Z][\w&.'’-]*){0,4}"
_PARTNERED = (
    r"(?:\b(?i:I'?m|I’m|I am|I['’]ve|I have|we['’]?re|we are|we['’]ve|we have)"
    rf"|(?<![\w$€£])(?P<poster>{_POSTER})[ \t]+(?:is|has))"
    r"\s+(?i:(?:currently|now)\s+)?(?i:working|partnering|partnered)\s+(?i:(?:closely|exclusively)\s+)?"
    r"(?i:with)\s+(?i:an?|one\s+of|several(?:\s+of)?)\s+"
)
_A_COMPANY = (
    r"(?:company|companies|start-?up|scale-?up|firms?|business|organi[sz]ation|labs?|powerhouse"
    r"|consultancy)"  # "a leading technology consultancy to recruit experienced AI Engineers" (4539)
)
_A_JOB = (
    r"(?:engineers?|scientists?|developers?|architects?|researchers?|managers?|directors?|"
    r"leads?|leader|head|specialists?|consultants?|analysts?)"
)
# The job wanted, close after its verb: no "to", "for" or "that" between them, so "looking for
# a way for analysts to" and "seeking to help engineers" name no hire.
_THE_JOB = r"(?:(?!(?:to|for|that|which|of|how|with|by|in)\b)[\w/&+-]+,?\s+){0,7}?" + _A_JOB + r"\b"
# One character of the clause between the partner and its hire, where the hire is not the
# poster's own: never at "and are looking for", "and we're hiring", "and need to recruit",
# "and would like to hire", or "and are excited to be looking for" (HIR-893, HIR-1173), so
# "We're working with several enterprise clients and need to recruit an AI Engineer" is the
# employer speaking of its customers.
_NOT_OUR_HIRE = (
    r"(?:(?!(?i:\band\s+(?:(?:(?:we|I)(?:['’](?:re|m|d|ll|ve)|\s+(?:are|am))?|are|am)\s+)?"
    r"(?:(?:also|now|currently|actively)\s+)*"
    r"(?:(?:(?:excited|pleased|thrilled|proud|happy|delighted|eager|keen|ready)\s+to\s+be\s+)?"
    r"(?:looking|seeking|hiring|recruiting)\b"
    r"|(?:needs?|wants?|(?:would\s+)?like|hopes?|plans?|aims?|wish(?:es)?)\s+to\s+"
    r"(?:hire|recruit|find|appoint|identify|bring\s+on|look\s+for)\b)))[^.\n])"
)
# A hire for the poster's own team: "an AI Engineer to join us", "to join our team" (HIR-893).
_JOINS_US = r"(?![^.\n]{0,80}?(?i:\bto\s+join\s+(?:us|our)\b))"
_CLIENT_CUES = tuple(
    re.compile(p)
    for p in (
        # "I'm working with a well-established US security systems integrator … They're
        # looking for" (3971); "We are working with a leading AI and technology consultancy
        # … They are looking for" (1194); "James Search Group is working closely with a
        # top-tier global … carrier to identify an AI/ML Engineer to join their" (2561).
        # The client's hire must follow within the next sentence or two; "We're partnering
        # with an early-stage AI-for-Science company …" puts two long sentences before
        # "They're now looking for" (4132, HIR-804), so the reach is 600 characters.
        rf"{_SUBJECT}\s+(?:currently\s+)?(?i:working|partnering|partnered)\s+(?i:(?:closely|exclusively)\s+)?"
        rf"(?i:with)\s+(?i:an?)\s+(?s:.){{0,600}}?(?i:{_CLIENT_HIRES})",
        # "People Hive is supporting a client in the search for" (2814).
        rf"{_SUBJECT}\s+(?i:supporting|assisting)\s+(?i:an?|our)\s+(?i:client)\s+(?i:in\s+(?:the|their)\s+search|to\s+(?:find|hire|recruit|identify))\b",
        # "Our client is seeking a senior, hands-on engineer" (1748); "Our client in Berlin
        # is expanding its AI capabilities and is looking for" (288). "Our client" and then
        # a lower-case word, so a named client ("Our client, Acme,") is read by the
        # employer cues instead.
        r"(?i:\bour\s+client)(?:\s+in\s+[A-Z][\w-]*(?:[ \t]+[A-Z][\w-]*){0,2})?\s+(?i:is)\b[^.\n]{0,80}?"
        # The verb must take a person ("seeking a senior engineer"), so "Our client is a bank
        # seeking to modernise" at a consultancy is not read as a recruiter's.
        r"(?i:\b(?:seeking|looking\s+for|hiring|recruiting|searching\s+for)\s+(?:an?|the|two|three|several|\d+)\b)",
        # "Our clients are Series B to pre IPO software companies" (3941), only beside a line
        # that sends the candidate to a client: "Nothing is shared with a client until you
        # have said yes".
        r"(?is:\bour\s+clients\s+are\b.*\b(?:nothing|your\s+(?:cv|details|profile|application|resume))"
        r"\s+(?:is|are|will\s+be|gets?)\s+(?:\w+\s+)?(?:shared\s+with|sent\s+to|forwarded\s+to|passed\s+(?:on\s+)?to|presented\s+to)\s+(?:a|the|our|any)\s+client)",
        # "My client is a well-funded ($100M Series A) AI research lab" (4035, HIR-780): a
        # company never calls an employer "my client", so the wording alone is enough. A
        # lower-case word after it, so a named client ("My client, Acme,") is not caught.
        r"(?i:\bmy\s+client)\s+(?i:is|has)\s+[a-z(]",
        # "Our client is an established technology-driven organisation … expanding their
        # engineering team" (2635, HIR-780): the client described, then the role joining the
        # client's team. A consultancy describing its own client ("Our client is a bank …
        # you will join our team") is not caught: the team is never "their" team.
        r"(?i:\bour\s+client)\s+(?i:is|has)\s+[a-z][^.\n]{0,200}(?s:.){0,400}?"
        r"(?i:\b(?:join|joining|expanding|expand|growing|grow|building|build)\s+their\s+(?:[\w-]+\s+){0,2}teams?\b)",
        # The data-quality audit of 2026-12-14 (HIR-804), each from a stored job:
        # "Our client is a venture backed Physical AI company" right under the heading "About
        # the company:" (4126): the company the posting is about is the client, so the client
        # is the one hiring. Without the heading, "Our client is a …" alone stays a
        # consultancy's customer.
        r"(?i:(?:^|\n)[ \t]*(?:#+[ \t]*)?(?:\*\*)?(?:about[ \t]+(?:the[ \t]+)?)?"
        r"(?:company|client|employer|organi[sz]ation)(?:\*\*)?[ \t]*:?[ \t]*(?:\*\*)?[ \t]*\n\s*"
        r"our\s+client\s+(?:is|has)\b)",
        # "AI Futures are engaged on the search for a Senior AI Engineer to work at a top
        # financial services organisation" (4159): a search firm's own words.
        r"(?i:\b(?:is|are|we'?re|we’re)\s+(?:currently\s+|exclusively\s+)*(?:engaged|retained)"
        r"\s+(?:on|in|for)\s+(?:the|a|this)\s+search\s+for\s+(?:an?|two|three|several|\d+)\b)",
        # "A Senior Machine Learning Engineer is sought for a growing engineering team" (4170):
        # the hire wanted for a team or company described, never "our" one.
        r"(?i:\bis\s+(?:being\s+)?sought\s+(?:for|by)\s+an?\s+(?![^.\n]{0,80}\b(?:our|we)\b)[^.\n]{0,60}?"
        r"\b(?:team|company|business|firm|organi[sz]ation|start-?up|scale-?up|client|employer)\b)",
        # German: "Unser Klient ist ein etabliertes Technologie- und Softwareunternehmen"
        # (4158), and its heading "Das bietet unser Klient". "Klient" and "Mandant" are a
        # recruiter's words; "Kunde" (a consultancy's customer) is not caught.
        r"(?i:\bunser(?:e)?\s+(?:Klient|Mandant)(?:in)?\s+(?:ist|sucht)\b)",
        r"(?i:\b(?:bietet|bieten)\s+(?:unser|unsere)\s+(?:Klient|Mandant)(?:in)?\b)",
        # The data-quality audit of 2026-12-15 (HIR-811), each from a stored job.
        # The hire in the same sentence as the partner: "is partnering with a well-funded AI
        # startup in Seattle to recruit a Software Engineer" (2589), "to identify an AI / ML
        # Engineer" (4177), "an early-stage AI startup seeking a Founding Engineer" (3261),
        # "an established, forward-thinking organisation looking to appoint a Senior AI
        # Engineer" (2001), "several of the world's leading quantitative trading firms …
        # looking for exceptional engineers" (1694).
        # The partner must be a company or a client (HIR-893): "We're working with a modern
        # tech stack and are looking for a Senior Backend Engineer" is an employer's own hire.
        rf"{_PARTNERED}{_NOT_OUR_HIRE}{{0,120}}?\b(?i:{_A_COMPANY}|clients?)\b{_NOT_OUR_HIRE}{{0,160}}?"
        r"\b(?i:(?:(?:to|looking\s+to)\s+(?:hire|recruit|identify|find|appoint)"
        rf"|seeking|looking\s+for)\s+{_THE_JOB}){_JOINS_US}",
        # The same sentence, even with "and are looking for", when it explicitly puts the
        # hire on the client's team or behalf ("to join their team", "on their behalf",
        # HIR-1173).
        rf"{_PARTNERED}[^.\n]{{0,120}}?\b(?i:{_A_COMPANY}|clients?)\b[^.\n]{{0,160}}?"
        r"\b(?i:(?:(?:to|looking\s+to)\s+(?:hire|recruit|identify|find|appoint)"
        rf"|seeking|looking\s+for|hiring|recruiting)\s+{_THE_JOB}){_JOINS_US}"
        r"[^.\n]{0,80}?\b(?i:to\s+join\s+(?:their|its)\b|on\s+(?:their|its)\s+behalf\b)",
        # "on a high-impact Applied Scientist hire" (3161).
        rf"{_PARTNERED}[^.\n]{{1,120}}?\s(?i:on\s+an?)\s[^.\n]{{0,60}}?\b(?i:hire)\b",
        # "an Austin-based AI company expanding its engineering team" (1710), "a leading
        # quantitative trading firm that is expanding its AI engineering capability" (3249).
        rf"{_PARTNERED}[^.\n]{{0,120}}?\b(?i:{_A_COMPANY}\s+(?:that\s+is\s+|that['’]s\s+)?"
        r"(?:expanding|growing|building\s+out)\s+(?:its|their)\s+(?:[\w-]+\s+){0,3}(?:teams?|capability))\b",
        # The hire in a later sentence: "They're now looking to appoint a Head of AI" (4111),
        # "They're actively hiring Senior Software Engineers" (3396), "They are now hiring ML
        # Infrastructure Engineers" (4043).
        rf"{_PARTNERED}(?s:.){{0,600}}?\b(?i:they(?:['’]re|\s+are)\s+(?:(?:now|currently|actively)\s+)*"
        rf"(?:looking\s+to\s+(?:appoint|hire|recruit)|hiring)\s+{_THE_JOB})",
        # One person who opens the posting with the company they hire for: "I've partnered with
        # a New York startup building a consumer AI assistant" (3613).
        rf"\A\W*(?i:I['’](?:ve|m)\s+(?:partnered|partnering)\s+with\s+an?\s+[^.\n]{{0,80}}?\b{_A_COMPANY}\b)",
        # A recruiter by name, then the candidate's place at the partner: "Dex is partnering
        # with a Series A startup … You will join as a Senior AI Engineer" (2265), "You will
        # be the first engineering hire" (1913).
        rf"(?<![\w$€£])(?P<poster>{_POSTER})[ \t]+is\s+partnering\s+with\s+an?\s+"
        rf"[^.\n]{{0,60}}?\b{_A_COMPANY}\b[^.\n]{{0,200}}\.\s+"
        r"(?i:you(?:['’]ll|\s+will)\s+(?:join\s+as\s+an?|be\s+the\s+first)\s)",
        # "This role is with one of Dex's trusted partner companies" (3458, 3997), "This
        # opportunity is with one of our client companies" (4185).
        r"(?i:\bthis\s+(?:role|position|opportunity|job)\s+is\s+with\s+one\s+of\s+(?:our|[\w.]+['’]s)"
        r"\s+(?:[\w-]+\s+){0,2}(?:clients?|partners?)\b)",
        # "This role is being recruited by Calyptus on behalf of one of our clients" (2881), "on
        # behalf of an anonymous seed-stage startup" (2875); "Salt is currently hiring for one
        # of our clients" (1702).
        r"(?i:\bbeing\s+recruited\s+by\s+[^.\n]{1,60}?\s+on\s+behalf\s+of\s+(?:an?|one\s+of\s+our)\s)",
        r"(?i:\b(?:hiring|recruiting)\s+for\s+one\s+of\s+our\s+clients\b)",
        # "Signify Technology is recruiting a forward deployed engineering leader for an
        # early-stage AI company" (4070).
        rf"(?<![\w$€£])(?P<poster>{_POSTER})[ \t]+is\s+recruiting\s+an?\s+"
        rf"(?i:{_THE_JOB}\s+for\s+an?)\s+[^.,\n]{{0,50}}?\b(?:company|start-?up|scale-?up|firm)\b",
        # The client described between commas, then its hire: "Our client, a leading global
        # hedge fund, is looking for an Applied AI Engineer" (1184, 3226, 2732, 2735, 2990,
        # 3858), "My client, a global … firm are looking for a" (3804). A named client ("Our
        # client, Acme,") has no "a" there and is read by the employer cues.
        rf"(?i:\b(?:our|my)\s+client,\s+an?\s+[^.\n]{{1,160}}?\s(?:is|are)\s+(?:currently\s+)?"
        rf"(?:seeking|looking\s+for|hiring|recruiting)\s+{_THE_JOB})",
        # "My client are seeking a senior Engineer" (2863), "our client is looking for someone
        # like you" (2968), "Our client is looking for ML Engineer position" (3423).
        r"(?i:\bmy\s+client\s+are\s+(?:seeking|looking\s+for|hiring|recruiting)\b)",
        rf"(?i:\bour\s+client\s+is\s+looking\s+for\s+(?:someone\s+like\s+you|(?:[\w/-]+\s+){{0,4}}{_A_JOB}\s+position)\b)",
        # "Our client is an equal opportunity employer" (2267): only said of the one hiring.
        r"(?i:\bour\s+client\s+is\s+an\s+equal\s+opportunit(?:y|ies)\s+employer\b)",
        # German: "Für unseren Mandanten, einen der großen Finanzdienstleister …, suchen wir"
        # (2806, 2718); the heading "Über unseren Mandanten" (2955), in a translated posting
        # "About our client" (2812); "Wir besetzen Fach- und Führungspositionen exklusiv im
        # Auftrag unserer Mandanten" (863, 959). A law firm's own clients ("beraten wir unsere
        # Mandant:innen", 3572) match none of them.
        r"(?i:\bfür\s+(?:unseren\s+(?:Mandanten|Klienten)|unsere\s+(?:Mandantin|Klientin))\b[^.\n]{0,200}?\bsuchen\s+wir\b)",
        r"(?i:(?:^|\n)[ \t#*]*(?:über\s+unseren\s+(?:Mandanten|Klienten)|about\s+our\s+client)[ \t*:]*(?=\n|$))",
        r"(?i:\bbesetzen\b[^.]{0,120}?\bim\s+Auftrag\s+unserer\s+(?:Mandanten|Klienten)\b)",
        # "Über das Unternehmen / Unser Mandant zählt zu den führenden" (2625), "Der
        # Arbeitgeber / Unser Mandant gehört zu den 5 größten IT-Dienstleistern" (3906).
        r"(?i:(?:^|\n)[ \t#*]*(?:über\s+das\s+|das\s+|der\s+)?(?:Unternehmen|Arbeitgeber)[ \t*:]*\n\s*"
        r"unser\s+(?:Mandant|Klient)\b)",
        # The data-quality audit of 2026-12-16 (HIR-936): "is acting as an Employment Agency
        # in relation to this vacancy" is read with the poster's name, _SAYS_IT_IS_THE_AGENCY.
        # "This role is presented by a recruiting partner. Company name shared after an initial
        # conversation" (427). Clera's other postings, some for its own team, do not say it.
        r"(?i:\bthis\s+(?:role|position|job)\s+is\s+presented\s+by\s+a\s+recruiting\s+partner\b)",
        # The heading "Anonymised job description" on a line of its own (4350): the recruiter
        # took the employer's name out.
        r"(?i:(?:^|\n)[ \t#*]*anonymi[sz]ed\s+job\s+description[ \t*:]*(?=\n|$))",
        # German: "Für unseren Kunden besetzen wir ab sofort folgende Position" (4435,
        # HIR-997). "Kunde" alone is also a consultancy's customer; filling a position for
        # one is a recruiter's work.
        r"(?i:\bfür\s+(?:unseren|einen\s+unserer)\s+Kunden\b[^.]{0,80}?\bbesetzen\s+wir\b"
        r"[^.]{0,60}?\b(?:Position|Stelle)\b)",
        # The data-quality audit of 2026-12-18 (HIR-1128), each from a stored job.
        # "This is a full-time W2 position with our client - fully onsite" (4473). Not "a position
        # with our client success team", nor a named client ("our client, Acme"), nor "contract
        # to hire opportunity with our client" (3878), whose poster employs the person itself.
        r"(?i:\bposition\s+with\s+our\s+client(?=\s+[-–—]\s|\s+in\s|\.|\s*(?:\n|$)))",
        # "W2 contractor only as position is a contract to hire" (4501): a staffing firm's words.
        r"(?i:\bW2\s+contractor\s+only\s+as\s+(?:the\s+)?position\s+is\s+a\s+contract\b)",
        # "Sorcer works with a profitable, growing applied AI company in London seeking a Senior
        # AI Engineer" (4541). _NOT_OUR_HIRE and _JOINS_US keep direct employers out (HIR-1173).
        rf"(?<![\w$€£])(?P<poster>{_POSTER})[ \t]+works\s+with\s+an?\s+{_NOT_OUR_HIRE}{{0,80}}?"
        rf"\b(?i:{_A_COMPANY})\b{_NOT_OUR_HIRE}{{0,40}}?\s(?i:(?:seeking|looking\s+for)\s+{_THE_JOB}){_JOINS_US}",
        # German: "suchen für ein junges Tech-Startup einen erfahrenen AI Engineer" (3438), "ist
        # als Personalvermittlung auf der Suche nach" (1817).
        r"(?i:\bsuchen\s+(?:wir\s+)?für\s+ein\s+(?:[\w-]+\s+){0,3}?[\w-]*(?:start-?up|unternehmen)"
        rf"\s+eine[nr]?\s+{_THE_JOB})",
        r"(?i:\bals\s+Personalvermittlung\s+auf\s+der\s+Suche\b)",
        # The data-quality audit of 2026-12-19 (HIR-1224), each from a stored job.
        # "Client: To Be Discussed Later" (4594, 1572, 2898), also with a line break after the
        # label.
        r"(?i:\bclient:\s*to\s+be\s+discussed\s+later\b)",
        # "Senior Machine Learning Engineer sought by a climate tech company" (4644).
        rf"(?i:\b{_A_JOB}\s+sought\s+by\s+an?\s+(?:[\w-]+\s+){{0,5}}?{_A_COMPANY}\b)",
        # German: "Für unseren Kunden suchen wir", and the hire may move to that customer, "Sehr
        # gute Übernahmechancen bei unserem Kunden" (4618). The first alone is also a
        # consultancy's wording.
        r"(?is:\bfür\s+unseren\s+Kunden\s+suchen\s+wir\b.*\bÜbernahme\w*\s+bei\s+unserem\s+Kunden\b)",
    )
)
# The sentence UK law has a recruiter write (HIR-936): "Oscar Associates (UK) Limited is acting
# as an Employment Agency in relation to this vacancy" (2831), "SThree_Germany is acting as an
# Employment Business" (2957), "Morgan Hunt is a … recruitment business … and acts as an
# Employment Agency in relation to permanent vacancies" (4349). The one saying it is named
# earlier in its sentence; _calls_itself_the_agency reads it (HIR-893).
_SAYS_IT_IS_THE_AGENCY = re.compile(
    r"(?i:\b(?:is\s+acting|acts)\s+as\s+an\s+employment\s+(?:agency|business)\s+in\s+relation\s+to)\b"
)
# Where a sentence ends: a line break, or a stop before a capital ("Ltd. is acting" goes on).
_SENTENCE_END = re.compile(r"\n|[.!?]\s+(?=[A-Z])")
# Who says it is any agency, or none: "any agency that acts as", "No third party is acting as".
_NO_ONE_AGENCY = re.compile(r"(?i:\b(?:no|any|not|never|nor|neither|third)\b)")
# A leading introductory phrase before the agency's name ("For this role, Morgan Hunt is acting",
# "Please note Morgan Hunt is acting", "In respect of this vacancy, Morgan Hunt …", HIR-1173).
_AGENCY_INTRO = re.compile(
    r"^(?i:(?:please\s+)?note(?:\s*,\s*|\s+)(?:that\s+)?"
    r"|(?:for|in\s+(?:relation\s+to|respect\s+of|connection\s+with|this\s+instance)"
    r"|with\s+respect\s+to|under|pursuant\s+to|regarding|on\s+(?:behalf\s+of|this\s+occasion)"
    r"|as\s+an?)\b[^,\n]{0,80},\s*)"
)
# A relative/complement word inside the clause before "acts as" / "is acting as": only allowed
# when the subject defines itself with "is a … that/which … and" ("Morgan Hunt is a recruitment
# business that specialises in tech and acts as"), never when the subject governs another firm
# ("Acme works with a partner that … and acts as", "Acme confirms that Reed … and is acting as").
_AGENCY_RELATIVE = re.compile(r"(?i:\b(?:that|which|who|whose)\b)")
_SELF_RELATIVE = re.compile(
    r"(?i:\bis\s+an?\s+(?:(?!\b(?:that|which|who|whose)\b).){1,120}?\b(?:that|which)\b"
    r"(?:(?!\b(?:that|which|who|whose)\b).){1,120}?\band\s*$)"
)
# Marks and symbols around a recruiter's name: "®", "™", and an emoji ("Code Compass 🧭",
# HIR-780).
_MARKS = re.compile(r"[®™©\u2190-\u2bff\U0001f000-\U0001faff\ufe0f]")

# Employers known under several names, written the one way they are shown. Keyed by
# dedup.company_key, so its own aliases ("Ernst & Young" and "EY"; "AWS EMEA SARL" and
# "Amazon Web Services") land here already joined.
DISPLAY_ALIASES = {
    "ey": "EY",
    "amazonwebservices": "Amazon Web Services",
    # The data-quality audit of 2026-12-03 (HIR-590): board slugs and second names.
    "archer56": "Archer",
    "archer": "Archer",
    "axon": "Axon",
    "openai": "OpenAI",
    "doordash": "DoorDash",
    "doordashhighvolume": "DoorDash",
    "flagshippioneering": "Flagship Pioneering",
    "flagshippioneeringinc": "Flagship Pioneering",
    # HIR-623: the cleanup's dry run split one feed slug two ways ("Scale", "Scale AI"), and
    # read Hudson River Trading's own short name off a repost.
    "scaleai": "Scale AI",
    "hrt": "Hudson River Trading",
    # The data-quality audit of 2026-12-08 (HIR-703): "Amazon.com Inc." (3445, 1947) is the
    # Amazon that other jobs store as "Amazon Inc.". Not "Amazon.com Services LLC" or
    # "Amazon Web Services": those stay their own names.
    "amazoncom": "Amazon",
    # The employer clean-up's dry run of 2026-12-08 (HIR-703): "Capital One Financial
    # Corporation" (1668, 3264) and "Capital One Financial Corp" (2112) are the Capital One
    # that 1800 stores as "Capital One Group".
    "capitalonefinancial": "Capital One",
    # The data-quality audit of 2026-12-10 (HIR-745): "TikTok USDS JV" (3770, 3653, 1785) is
    # the "TikTok USDS Joint Venture" its own postings name ("TikTok USDS Joint Venture LLC
    # is dedicated to"); two recruiters shown under their short names, without the legal
    # form or the parent group ("CareerValue B.V.", "TEKsystems c/o Allegis Group").
    "tiktokusdsjv": "TikTok USDS Joint Venture",
    "careervalue": "CareerValue",
    "teksystemscoallegis": "TEKsystems",
    # The data-quality audit of 2026-12-12 (HIR-775): "Facebook" (3935, 3352, 3268, 2771,
    # 2748, 2746, 2681, each posting opening "Meta …") is the Meta ten other jobs show.
    # dedup.company_key already folds "Facebook" and "Meta Platforms" into "meta".
    "meta": "Meta",
    # The data-quality audit of 2026-12-13 (HIR-780): "Skdse" (4092, 4093, 1679) is the
    # board's code for Stark, whose postings open "At Stark, we forge the future".
    "skdse": "Stark",
    # The data-quality audit of 2026-12-15 (HIR-811): the board's code "mistral.ai" (34 jobs)
    # and "Mistral" (one) are Mistral AI; "ATOMS Careers page" (4190), whose posting opens
    # "Atoms is building the machines"; and a recruiter stored with its branch, "Big Wave
    # Digital - USA" (3396, 2558, 4011), or with its legal form (1832, 2833).
    "mistral": "Mistral AI",
    "mistralai": "Mistral AI",
    "atoms": "Atoms",
    "bigwavedigital": "Big Wave Digital",
    "hackajob": "Hackajob",
    "staffworx": "Staffworx",
    # The data-quality audit of 2026-12-16 (HIR-936): a recruiter stored with its slogan,
    # "Templeton & Partners - Innovative & Inclusive Hiring Solutions" (2740).
    "templetonpartnersinnovativeinclusivehiringsolutions": "Templeton & Partners",
    # The data-quality audit of 2026-12-17 (HIR-997): a missing space (4410, 1669), a name
    # stored with a second brand (4407, whose posting says "DecisionPoint seeks"), a stray
    # space (4434), and a recruiter in capitals (4392, whose posting writes "Kyyba").
    "paloaltonetworks": "Palo Alto Networks",
    "decisionpointcortek": "DecisionPoint",
    "zbwleibnizinformationszentrumwirtschaft": "ZBW - Leibniz-Informationszentrum Wirtschaft",
    "kyyba": "Kyyba",
    # The data-quality audit of 2026-12-18 (HIR-1128): one employer under two names: "Nvidia"
    # (2890), "Tik Tok" (1880), "International Business Machines Corporation" (3740), and the
    # board code of Ai2 (1387, 1388, 1389, 1390; see PRODUCT_OF for 3819).
    "nvidia": "NVIDIA",
    "tiktok": "TikTok",
    "internationalbusinessmachines": "IBM",
    "thealleninstitute": "Allen Institute for AI",
    # The data-quality audit of 2026-12-19 (HIR-1224): one employer under two names, each the
    # whole second name as stored. Not "PwC Fintech Engineering" (2109), a company of its own.
    "visatechnologyandoperations": "Visa",  # 2573, 1777
    "visau": "Visa",  # 1937, "Visa U.S.A. Inc."
    "pricewaterhousecooperswpg": "PwC",  # 2230
    "akamaitechnologies": "Akamai",  # 3148
    "chimefinancial": "Chime",  # 2759
    "crowellp": "Crowe",  # 4219
    "generalmotorsgm": "General Motors",  # 4383, 4129
    "generalmotorscompany": "General Motors",  # 2891
    "hyatthotels": "Hyatt",  # 1667
    "imctrading": "IMC",  # 3545, 3119, 2994
    dedup.company_key("KPMG AG Wirtschaftsprüfungsgesellschaft"): "KPMG",  # 3701
    "lululemonathletica": "Lululemon",  # 1867, 1530
    "pinterestengineering": "Pinterest",  # 1953
    "signalidunagruppe": "SIGNAL IDUNA",  # 4104
    "signalidunakrankenversicherungag": "SIGNAL IDUNA",  # 1114, 830
    "smartlyiosolutions": "Smartly.io",  # 110
    "tsmctaiwansemiconductormanufacturingcompany": "TSMC",  # 3020
    "amazonwebservicesaws": "Amazon Web Services",  # 3827, 2805
    "slalomconsulting": "Slalom",  # 2703
    "andurilindustries": "Anduril",  # 1853
    "wovenbytoyota": "Woven by Toyota",  # 3197, 3198
    # Follow-up to the 2026-12-19 audit (HIR-1232): Aristocrat Gaming is Aristocrat's
    # land-based gaming unit; 3505 and 4576 both open "Aristocrat is seeking an AI/ML
    # Engineer for its Gaming Analytics team".
    "aristocratgaming": "Aristocrat",  # 3505
}

# A product a company posts under, and the company (HIR-703): "Kimchi" (3436) is Cast AI's
# inference product. Keyed by dedup.company_key. Used only when the posting itself names the
# company ("Made by Cast AI"), so another employer that happens to share the product's name
# keeps its own.
PRODUCT_OF = {
    "kimchi": "Cast AI",
    # HIR-745: "Builders" (3809) posts the AI Engineer role of the platform it builds, and
    # the posting names it as the employer: "an AI Engineer at Superpower Hub".
    "builders": "Superpower Hub",
    # HIR-936: a TikTok page's name a board put on "TikTok USDS Joint Venture LLC is seeking"
    # (4323) and "The Data Platform team at the TikTok USDS Joint Venture" (2116).
    "tiktokeconomicimpact": "TikTok USDS Joint Venture",
    # HIR-997: the board's code "Applied" (4463, 1445 and 14 more), on postings that open
    # "Applied Intuition, Inc. is powering the future of physical AI".
    "applied": "Applied Intuition",
    # The data-quality audit of 2026-12-18 (HIR-1128): names a board cut short or made up, on
    # postings that name the employer: "The Chief AI Engineer at Shield AI" (4523, 4524), "About
    # Analog Devices" (4546), "Trimble is an industrial technology company" (2155), "Via Agentic
    # is a small AI consultancy" (3528), "Amazon AWS Quick is seeking" (2693), "Kanu AI is
    # hiring" (1786), "About SERGENTA AI" (2861, 2650), "our culture deck at TENEX.AI" (2944),
    # "at the Allen Institute for AI (Ai2)" (3819).
    "shield": "Shield AI",
    "adspain": "Analog Devices",
    "100": "Trimble",
    "mexicodev": "Via Agentic",
    "alternanceamazon": "Amazon",
    "a16z": "Kanu AI",
    "looslitechsolutions": "SERGENTA AI",
    "tenex": "TENEX.AI",
    "alleninstitute": "Allen Institute for AI",
    # The data-quality audit of 2026-12-19 (HIR-1224): a club's name a board put on a Vinted job
    # ("op Vinted Marketplace", 1206), and a short name ("United Airlines is seeking", 1737).
    "ecommerceaiclub": "Vinted",
    "united": "United Airlines",
}

# Names a job board put on another employer's posting (HIR-1128), as dedup.company_key gives
# them. Used only when the posting opens by naming who hires ("Dialogue AI is seeking a", 4497,
# stored as "The Roar"): some of these are companies that hire too, and their own postings open
# with their own name ("The Roar is hiring", 3968) or with none, and keep it. Not a rule for
# every name: a parent, a subsidiary or a short name opens a posting the same way ("Accruent is
# seeking" at Fortive, 4194; "AMD is seeking" at Advanced Micro Devices, 4409).
BORROWED_NAMES = frozenset(
    dedup.company_key(n)
    for n in (
        "The Roar",  # 4497, Dialogue AI
        "Ashby, Inc.",  # 4499, Machina Cognita Technologies
        "URise",  # 3650, 4064, Anthropic
        "Net Influencer",  # 3473, Manychat
        "Adam AI Labs, Inc",  # 3399, Interfaze
        "Game Companies",  # 3232, Epic Games
        "Warmada",  # 3192, SambaNova Systems
        "Software",  # 2118, BetterHelp
        "EducationPals",  # 2100, DexCare
        "Latitude",  # 1922, Fairphone
        "CDFAM - Computational Design Symposium",  # 4592, Divergent (HIR-1224)
    )
)

# A name a feed clipped, the company as a LinkedIn job link spells it
# ("…-at-deeprec-ai-4500277446"), and the whole name (HIR-997): "AI" is what was left of
# "DeepRec.ai" (4377). Keyed by dedup.company_key. Used only when the posting's link names
# that company, so any other company stored as "AI" keeps its name.
CLIPPED_IN_LINK = {
    "ai": ("deeprec-ai", "DeepRec.ai"),
}

# A department a company posts under, the company's own careers-site name (as _site_label
# gives it), and the company (HIR-721): "Ent Digital Experience" (3659) is a UnitedHealth
# Group department, posted on careers.unitedhealthgroup.com. Keyed by dedup.company_key.
# Used only when the posting's link is on that site, so a company that happens to share the
# department's name keeps its own. Nothing general tells a department from a company, so
# add an entry only from a stored job seen with it.
DEPARTMENT_OF = {
    "entdigitalexperience": ("unitedhealthgroup", "UnitedHealth Group"),
}

# A legal form at the end of a name ("Databricks, Inc.", "Reply AG"), and the branch or
# country words a group of companies adds ("Reply Group", "Reply Deutschland SE"). Dropped
# from the name shown only when the same employer is stored under another spelling too
# (shown_names, HIR-703). Not "International": it is part of the name ("T-Systems
# International", 2725), not a branch tag (HIR-721 follow-up).
_LEGAL_FORMS = (
    "gmbh ag se inc ltd llc co kg ug bv b.v sa s.a sarl sas sl srl spa plc limited corp "
    "corporation nv ab oy pte pty kgaa mbh"
).split()
_LEGAL_TAIL = re.compile(
    r"(?<=\S)[\s,]+(?:" + "|".join(re.escape(f) for f in _LEGAL_FORMS) + r")\.?$", re.IGNORECASE
)
_BRANCH_WORDS = frozenset(
    "group holding holdings emea europe eu dach germany deutschland uk us usa ireland france "
    "netherlands systems global".split()
)
# Words that end one employer's longer name ("Adobe Systems", "Accenture Global") but that
# dedup.company_key keeps, because alone they do not show the shorter name is the same
# company (HIR-721). name_key drops them so the two spellings are compared at all; the
# name shown loses the word only where the shorter name is stored too (shown_names).
_NAME_TAILS = frozenset(("systems", "global"))

_SPACES = re.compile(r"\s+")
_LEADING_NUMBER = re.compile(r"^\d{2,}\s+(?=[^\d\s])")
_CAREERS_SUFFIX = re.compile(
    r"(?<=\S)(?:\s+(?:careers(?:\s+page)?|jobs|karriere))+$", re.IGNORECASE
)
# A feed's mark on an employer it renamed ("Adobe (old)", HIR-721).
_OLD_SUFFIX = re.compile(r"(?<=\S)\s*\(old\)$", re.IGNORECASE)
# A head-office address after the name ("aconium GmbH Hauptsitz Berlin", HIR-721).
_HEAD_OFFICE = re.compile(r"(?<=\S)\s+Hauptsitz\b.*$", re.IGNORECASE)
# A job title a board put in front of the company ("Principal AI/ML Engineer @ Pragmatike",
# HIR-745): the part after the last " @ " is the company.
_TITLE_AT = re.compile(r"^.*\S\s+@\s+(?=\S)")
# A job-board name a feed appends to the employer ("Talon.One LinkedIn", HIR-1154),
# optionally after a separator ("-", "–", "—", "|", "via", "on", "über") or in
# parentheses ("Talon.One (LinkedIn)"). Only unambiguous board names, never standalone
# ("LinkedIn" stays "LinkedIn") and never a stored "via LinkedIn" mark.
_BOARD_SUFFIX = re.compile(
    r"(?<=\S)(?:\s*\((?:linkedin|indeed|stepstone|glassdoor|ziprecruiter)\)"
    r"|\s+(?:(?:[-–—|]|via|on|über)\s+)?(?:linkedin|indeed|stepstone|glassdoor|ziprecruiter))$",
    re.IGNORECASE,
)
_BOARD_CONNECTORS = frozenset(("via", "on", "über"))
# Words a board glues onto an employer's slug ("doordashusa", "Artefactlinkedin",
# "sonyinteractiveentertainmentglobal", HIR-721); tried off when the whole slug is not in
# the posting text.
_SLUG_TAILS = ("linkedin", "global", "usa", "group", "gmbh", "inc")

# A company name in running text: up to five capitalised words, "&", "and" or "of" between
# them. Group "name" in every cue pattern below.
_WORD = r"[A-Z][\w&.'’-]*"
# A name never starts inside a word or a number: "$50M and is looking for" names no "M"
# (HIR-745, the reviewer note on HIR-623).
_NAME = rf"(?<![\w$€£])(?P<name>{_WORD}(?:[ \t]+(?:&|and|of|{_WORD})){{0,4}})"
# The same name with no full stop in it, for cues that a sentence before can run into
# ("Staff ML Engineer. Plaid powers the", HIR-654). Initials in front of the first word are
# part of the name ("J.P. Morgan's AI team", "C.H. Robinson powers the", HIR-1172): two or
# more, so a sentence's last word ("Engineer.") is never taken for one.
_WORD_IN_SENTENCE = r"[A-Z][\w&'’-]*"
_INITIALS = r"(?:[A-Z]\.){2,}[ \t]*"
_NAME_IN_SENTENCE = (
    rf"(?<![\w$€£.])(?P<name>(?:{_INITIALS})?{_WORD_IN_SENTENCE}"
    rf"(?:[ \t]+(?:&|and|of|{_WORD_IN_SENTENCE})){{0,4}})"
)
# "X powers the": the weakest cue, as products power things too ("Our AI Platform powers
# the next generation of care", HIR-1172). A name it gives loses to one any other cue gives,
# and one that follows "Our", "Your", "Its", "Their" or "This" is never taken.
_POWERS = rf"{_NAME_IN_SENTENCE}\s+(?i:powers)\s+(?i:the)\b"
_POSSESSIVE_LEADS = frozenset(("our", "your", "its", "their", "this"))
_CUES = tuple(
    re.compile(p)
    for p in (
        rf"(?i:\bon behalf of|\bour client,?|\bclient:|\bemployer:|\bhiring company:|\bcompany:)\s+{_NAME}",
        # A label glued to the field before it by the scrape ("Full-timeCompany: Market Muse",
        # HIR-623): the same cue, after a lower-case letter instead of a word boundary.
        rf"(?<=[a-z])(?:Company|Employer):\s+{_NAME}",
        rf"{_NAME}\s+(?i:is|are)\s+(?i:seeking|hiring|looking for|searching for|recruiting)\b",
        # "Reddit seeks an experienced machine-learning infrastructure professional" (4124,
        # HIR-804).
        rf"{_NAME}\s+(?i:seeks)\s+(?i:an?|the|two|three|several)\b",
        # "Airbnb was born in 2007 when two hosts welcomed three guests" (4117, HIR-804).
        rf"{_NAME}\s+(?i:was)\s+(?i:born|founded|established)\s+(?i:in)\s+(?:19|20)\d\d\b",
        # Not "X is a plus / bonus / must": that names a requirement, not the employer
        # ("German is a bonus", HIR-600).
        rf"{_NAME}\s+(?i:is)\s+(?i:a|an|the)\s+(?!(?i:(?:big|huge|strong|definite|great)\s+)?(?:plus|bonus|must|advantage|requirement|prerequisite|benefit|nice)\b)",
        rf"(?i:\bjoin|\babout)\s+{_NAME}",
        rf"(?i:\bat)\s+{_NAME},\s+(?i:we|you)\b",
        rf"(?i:\bfuture of)\s+{_NAME}['’]s\b",
        rf"{_NAME},\s+(?i:established|founded)\s+in\b",
        # Dutch postings on Dutch boards (HIR-687): "Omoda Brands zoekt een AI Engineer",
        # "Zypp is een innovatief softwarebedrijf", "Bij Zypp werken we", and the heading
        # "Over Zypp" (About Zypp) on a line of its own.
        rf"{_NAME}\s+(?i:zoekt|is op zoek naar)\b",
        # Not "Engels is een pré / pluspunt / must": a requirement, as in English above.
        rf"{_NAME}\s+(?i:is)\s+(?i:een)\s+(?!(?i:(?:grote|sterke)\s+)?(?:pr[eé]|plus|pluspunt|must|vereiste|voordeel|vereist)(?:\W|$))",
        rf"(?i:\bbij)\s+{_NAME}\s+(?i:werken we|werk je)\b",
        rf"(?:^|\n)(?i:over)[ \t]+{_NAME}[ \t]*(?=\n|$)",
        # The data-quality audit of 2026-12-09 (HIR-623), each from a stored repost that kept
        # "via <reposter>" although its posting names the employer:
        # "Plaid is proud to be an equal opportunity employer" (3263);
        rf"{_NAME}\s+(?i:is)\s+(?i:proud to be\s+)?(?i:an?)\s+(?i:equal opportunity employer)\b",
        # "Clay is building a self-learning revenue engine" (4291, HIR-936);
        rf"{_NAME}\s+(?i:is building)\s+(?i:an?|the)\b",
        # "Melotech has raised more than $16M", "Melotech is revolutionizing media" (2246);
        rf"{_NAME}\s+(?i:has|have)\s+(?i:raised)\b",
        rf"{_NAME}\s+(?i:is)\s+(?i:revolutioni[sz]ing|transforming|redefining|reinventing)\b",
        # "Es gibt gute Gründe für eine Karriere bei KPMG" on a German repost (777);
        rf"(?i:\bkarriere bei)\s+{_NAME}",
        # a board's heading "Plaid# Staff Machine Learning Engineer" on its own line (2185).
        rf"(?:^|\n){_NAME}#[ \t]",
        # A recruiter's heading over the client's name: "Working @ Sonder Health" (4096, HIR-780).
        rf"(?i:\bworking)[ \t]+@[ \t]+{_NAME}",
        # "Base salary is only one part of Group One Trading's total compensation" (4404,
        # HIR-997).
        rf"{_NAME}['’]s\s+(?i:total\s+compensation)\b",
        # HIR-654: "Plaid powers the tools millions of people rely on" (2185), and a team of
        # the employer hiring, "Google's YouTube team seeks a Software Engineer" (2104). A
        # skill or a place caught here ("Python powers the", "London's AI team is hiring") is
        # dropped by _not_employers, as for every cue. The name never runs across a full stop:
        # "Staff ML Engineer. Plaid powers the" names Plaid.
        _POWERS,
        rf"{_NAME_IN_SENTENCE}['’]s\s+(?:{_WORD}[ \t]+){{0,3}}(?i:teams?)\s+"
        r"(?i:seeks|is\s+seeking|is\s+hiring|is\s+looking\s+for|is\s+recruiting)\b",
    )
)
# The first words of a posting that opens with who hires: "Fairphone is hiring" (HIR-1128).
_OPENS_HIRING = re.compile(rf"\s*{_NAME}\s+(?i:is)\s+(?i:seeking|hiring|looking for)\b")
# Words that start a cue match without being a company.
_NOT_NAMES = frozenset(
    (
        "we",
        "our",
        "the",
        "this",
        "you",
        "your",
        "us",
        "it",
        "they",
        "he",
        "she",
        "a",
        "an",
        "join",
        "about",
        "company",
        "the company",
        "team",
        "the team",
        "role",
        "the role",
        "position",
        "job",
        "client",
        "our client",
        "candidate",
        "who",
        "what",
        "why",
        "how",
        "here",
        "there",
        "contact",
        "home",
        "jobs",
        "careers",
        "impressum",
        "imprint",  # page navigation (HIR-623)
        # A sentence after a colon ("Join a fast-growing company: Work on AI infrastructure",
        # 3727, HIR-745).
        "work",
        # The field, not a company: "a company where physics AI is the product" (4377, HIR-997).
        "ai",
        # "Client: TBD", and "Client: To be discussed" cut at its first capital (HIR-1224).
        "to",
        "tbd",
        "tba",
    )
)
# AI products that "power" things in postings but never hire (HIR-1172): "Claude powers the
# assistant". Their makers (Anthropic, OpenAI) stay possible employers.
_PRODUCT_WORDS = frozenset(("claude", "chatgpt"))
_CONNECTORS = ("&", "and", "of")
# Sentence openers a capitalised-word match can pick up in front of the name
# ("Today Capgemini is seeking"); dropped from the front.
_OPENERS = frozenset(
    (
        "today",
        "currently",
        "now",
        "here",
        "why",
        "at",
        "join",
        "about",
        "so",
        "this",
        "our",
        "your",
        "we",
        "and",
        "also",
        "role",
        "position",
    )
)
_TOKEN = re.compile(r"[\w&]+")
# A page's navigation glued onto the name by the scrape ("AboutContact", "CompanyMarket
# Muse"): only a run of navigation words is dropped ("AboutContact" is no name at all);
# anything else is kept whole (HIR-623), so CompanyCam, ContactOut, EmployerOne and
# "AboutYou GmbH" keep their names. "CompanyMarket Muse" stays as read and loses the vote
# to "Market Muse", which the glued "Company:" label gives the same posting.
_GLUED_LABEL = re.compile(r"^(?:About|Contact|Company|Employer|Unternehmen)(?=[A-Z])")
# The same navigation glued onto the end of a name ("Market MuseAbout the Company").
_GLUED_TAIL = re.compile(r"(?<=[a-z])(?:About|Contact|Company|Employer|Unternehmen)$")
# A heading glued onto the same name opening the next line ("About Docu SketchDocu Sketch,
# with its …", 4442, HIR-997): the name twice, with no space between.
_GLUED_TWICE = re.compile(r"^([A-Z].{2,}[a-z\d])\1$")
_NAV_WORDS = frozenset(("about", "contact", "company", "employer", "unternehmen"))

# Names a cue can catch that are never the employer (HIR-623): a place ("New York is
# hiring" on a board's NYC roundup) and a skill ("LLMs is a plus", "Join Kubernetes…").
# Skills that are also companies stay possible employers; these are the ones seen as both.
_PLACE_WORDS = frozenset(
    (
        "germany deutschland europe emea dach uk unitedkingdom england usa us unitedstates america "
        "northamerica netherlands france spain italy switzerland austria ireland poland remote"
        # Languages (HIR-600): "German is a bonus" made job 933 "German".
        " german deutsch english englisch french französisch spanish italian dutch polish"
        # The same in Dutch (HIR-687): "Engels is een pré".
        " engels nederlands duits frans"
        # US states and postal abbreviations (HIR-1232): "Robotics Technologies LLC in Boston, MA
        # is seeking" (1720) and "in San Jose, CA seeks" (1968, 2199) otherwise read "MA" or "CA"
        # as the employer.
        " al ak az ar ca co ct de dc fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv"
        " nh nj nm ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy"
        " alabama alaska arizona arkansas california colorado connecticut delaware"
        " districtofcolumbia florida georgia hawaii idaho illinois indiana iowa kansas kentucky"
        " louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana"
        " nebraska nevada newhampshire newjersey newmexico newyork northcarolina northdakota ohio"
        " oklahoma oregon pennsylvania rhodeisland southcarolina southdakota tennessee texas utah"
        " vermont virginia washington westvirginia wisconsin wyoming"
    ).split()
)
# Written as their names and keyed through company_key, so "Weights & Biases" matches
# however a posting spells it. "Gemini" and "Remote" stay blocked on purpose: in postings
# they are far more often a model and a work mode ("Gemini is a plus", "Remote is
# possible") than the employer of a repost. So does "Tableau" (HIR-600): it made a
# reposted analytics-engineer job (1063) "Tableau", and Tableau hires as Salesforce.
_VENDOR_SKILLS = frozenset(
    dedup.company_key(n)
    for n in (
        "Anthropic",
        "OpenAI",
        "Databricks",
        "Snowflake",
        "MongoDB",
        "Temporal",
        "Grafana",
        "Weaviate",
        "LangChain",
        "n8n",
        "Zapier",
        "Docker",
        "Dagster",
        "Prefect",
        "Cursor",
        "LiveKit",
        "Langfuse",
        "Weights & Biases",
        "Hugging Face",
        "CrewAI",
        "LlamaIndex",
        "Redis",
        "Elastic",
        "GitLab",
        "GitHub",
        "Pinecone",
        "Qdrant",
        "Chroma",
        "Agno",
        "Make",
    )
)
_TAXONOMY = Path(__file__).resolve().parent.parent / "taxonomy" / "skills.json"


@lru_cache(maxsize=1)
def _not_employers() -> frozenset[str]:
    """company_key of every tracked city and its other names, the place words above, and
    every skill's id, name and aliases except the vendors that are also employers."""
    keys = {dedup.company_key(n) for city, names in geo.CITIES.items() for n in (city, *names)}
    keys |= _PLACE_WORDS | _PRODUCT_WORDS
    for skill in json.loads(_TAXONOMY.read_text(encoding="utf-8"))["skills"]:
        for n in (skill["id"], skill["display"], *skill.get("aliases", [])):
            keys.add(dedup.company_key(n))
            keys.add(dedup.company_key(n) + "s")  # "LLMs"
    return frozenset(keys - _VENDOR_SKILLS - {""})


def _squash(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def clean_name(name: str | None) -> str | None:
    """The name tidied: spaces, a job title in front ("<title> @ <company>"), a leading
    number, a trailing job-board name ("Talon.One LinkedIn" → "Talon.One"), a "Careers"
    tail, known second names.
    Pure; None stays None, and a name that is only spaces becomes ""."""
    if name is None:
        return None
    s = _SPACES.sub(" ", name).strip()
    s = _TITLE_AT.sub("", s)
    s = _LEADING_NUMBER.sub("", s)
    while True:
        prev = s
        if not is_via(s):
            stripped = _BOARD_SUFFIX.sub("", s)
            if (
                stripped
                and stripped.casefold() not in _BOARD_CONNECTORS
                and any(c.isalnum() for c in stripped)
            ):
                s = stripped
        s = _CAREERS_SUFFIX.sub("", s)
        s = _OLD_SUFFIX.sub("", s)
        office = _HEAD_OFFICE.sub("", s)
        if office != s:  # the legal form before the address goes with it
            s = without_legal_form(office)
        if s == prev:
            break
    return DISPLAY_ALIASES.get(dedup.company_key(s), s)


def is_reposter(name: str | None) -> bool:
    return dedup.company_key(name) in REPOSTERS


def is_via(name: str | None) -> bool:
    """Whether this is a stored "via <reposter>" mark rather than an employer's name: a known
    reposter, or since HIR-775 a recruiter its posting showed to hire for a client it does
    not name (any name after the lower-case "via ", which no employer's name starts with)."""
    return bool(name) and name.startswith(VIA) and bool(name[len(VIA) :].strip())


def _client_cue(text: str | None) -> re.Match | None:
    """The first cue in the posting that says its poster fills the role for a client it does
    not name (_CLIENT_CUES, HIR-775), or None. Pure."""
    for cue in _CLIENT_CUES:
        m = cue.search(text or "")
        if m:
            return m
    return None


def recruits_for_unnamed_client(text: str | None) -> bool:
    """Whether the posting says its poster fills the role for a client it does not name. Pure."""
    return _client_cue(text) is not None


def _calls_itself_a_recruiter(name: str, text: str | None) -> bool:
    """Whether the posting says the poster, by its stored name, is a recruiting firm (HIR-811):
    "Ryder Reid Legal is a recruitment specialist" (1911), "Skyrocket Ventures is a recruiting
    firm" (4185), "Storm2 is a specialist FinTech recruitment firm" (3501), "at Enigma, we
    specialize in Generative AI recruitment" (4413, HIR-997). Only right after the stored
    name, so a company that sells to recruiting firms, or builds recruitment software, is
    not caught. Pure."""
    short = without_legal_form(name)
    return bool(
        short
        and re.search(
            rf"(?<!\w){re.escape(short)}(?i:\s+is\s+an?\s+(?:[\w-]+\s+){{0,6}}?"
            r"(?:recruitment|recruiting|staffing)\s+(?:firm|agency|specialist|consultancy|partner)\b"
            # Not "we specialize in software for / that automates / used in recruiting" or
            # "tools to improve recruiting": a clause connector or product-action participle
            # names what the company sells to recruiters, not what it does (HIR-1081,
            # HIR-1173). Tech-domain modifiers ("software recruitment", "product recruitment",
            # "platform engineering recruitment", "in-house recruitment") stay recruiters.
            r"|,?\s+we\s+speciali[sz]e\s+in\s+"
            r"(?:(?!(?:for|to|in|that|which"
            r"|automating|powering|improving|streamlining|supporting|enabling|simplifying"
            r"|moderni[sz]ing|transforming|used|built|designed|made)(?=\s))[\w-]+\s+){0,5}?"
            r"(?:recruitment|recruiting|staffing)"
            r"(?=\s*(?:[.,;\n]|$)|\s+(?:for|across|within)\b))",
            text or "",
        )
    )


def _calls_itself_the_agency(name: str, text: str | None) -> bool:
    """Whether the posting says the poster is the employment agency for this role (HIR-936):
    the sentence UK law has a recruiter write (_SAYS_IT_IS_THE_AGENCY), said by a subject
    whose first word is the stored name's first word (not possessive, and not named inside
    another firm's clause, HIR-1173), and by no "any", "no" or "third party" (HIR-893). Not
    the whole name: job 2831 is stored as "Oscar Technology" and says "Oscar Associates (UK)
    Limited is acting as". So "Reed, on behalf of Acme, is acting as an employment agency …",
    "Acme's partner Reed is acting …", or "any agency that acts as an employment agency in
    relation to our roles", leaves Acme its name. Pure."""
    first = re.split(r"[\W_]+", without_legal_form(name).strip(), maxsplit=1)[0].casefold()
    text = text or ""
    for m in _SAYS_IT_IS_THE_AGENCY.finditer(text):
        before = text[max(0, m.start() - 300) : m.start()]
        before = _SENTENCE_END.split(before)[-1]
        clause = before.rsplit(":", 1)[-1].lstrip()
        for _ in range(2):
            clause = re.sub(r"^[^\w]+", "", clause)
            stripped = _AGENCY_INTRO.sub("", clause)
            if stripped == clause:
                break
            clause = stripped
        clause = re.sub(r"^[^\w]+", "", clause)
        if _NO_ONE_AGENCY.search(clause):
            continue
        if not first:
            continue
        m_subj = re.match(rf"{re.escape(first)}(?!['’]s\b)(?:$|[\W_])", clause, re.IGNORECASE)
        if not m_subj:
            continue
        rest = clause[m_subj.end() :]
        if _AGENCY_RELATIVE.search(rest) and not _SELF_RELATIVE.search(rest):
            continue
        return True
    return False


def _via_name(name: str, text: str | None) -> str:
    """The recruiter's name as the "via" mark shows it (HIR-775): without "®", "™" or an emoji, and its
    legal form ("Aldenvere®" → "Aldenvere"), and the shorter name the cue itself calls it by
    when that is the start of the stored name ("People Hive HR Consultancies LLC", whose
    posting says "People Hive is supporting a client" → "People Hive"). Pure."""
    short = without_legal_form(" ".join(_MARKS.sub(" ", name).split())) or name
    m = _client_cue(text)
    poster = m.groupdict().get("poster") if m else None
    if poster:
        poster = _trim(poster)
        if poster != short and (short + " ").startswith(poster + " "):
            return poster
    return short


def _is_named_recruiter(name: str, text: str | None) -> bool:
    """Whether the posting's client cue names `name` as the one filling the role for a client
    it does not name ("Searchability is working with a …", HIR-804). Pure."""
    m = _client_cue(text)
    poster = m.groupdict().get("poster") if m else None
    return bool(poster) and dedup.company_key(_trim(poster)) == dedup.company_key(name)


def is_confidential(name: str | None) -> bool:
    """Whether this name says the employer is not named ("Confidential", "Vertraulich", and
    the stored "Unnamed client" mark itself, so a later run can still find the employer)."""
    return dedup.company_key(name) in CONFIDENTIAL or bool(_HEADCOUNT_NAME.search(name or ""))


# Recruiters that post jobs for many employers on a board of their own, under their own name,
# often under one title (HIR-817): Clera's board listed three different "Founding AI
# Engineer" jobs at once (construction documents in San Francisco, software for tradespeople
# in Berlin, B2B pricing). Kept as the employer shown (the name stays as it is); only dedup
# reads this list. As dedup.company_key gives them.
MANY_EMPLOYERS = frozenset(dedup.company_key(n) for n in ("Clera",))


def is_recruiter_board(name: str | None) -> bool:
    """Whether this is a recruiter that posts many employers' jobs on a board of its own
    (MANY_EMPLOYERS), as opposed to a "via" mark, a reposter or an unnamed employer. Only
    there has the wording of a job posted again been measured (HIR-965), so only there does
    dedup accept a reworded repost under the exact same title. Pure."""
    return dedup.company_key(name) in MANY_EMPLOYERS


@lru_cache(maxsize=65536)
def posts_for_many(name: str | None) -> bool:
    """Whether postings stored under this name can be for many different employers (HIR-817):
    a recruiter's own board (MANY_EMPLOYERS), a known reposter, a "via <recruiter>" mark, or
    a name that says the employer is not named ("Confidential", "Unnamed client"). Under such
    a name the same title is not evidence of the same job. Pure."""
    return (
        dedup.company_key(name) in MANY_EMPLOYERS
        or is_via(name)
        or is_reposter(name)
        or is_confidential(name)
    )


# The other names of one employer that HIR-1224 turns into the name on the left, written as
# the feeds write them: a title can still end in one ("AI Engineer at Slalom Consulting", stored
# as "Slalom"), and loses it as it did when that name was stored. An explicit list on purpose:
# PRODUCT_OF and dedup.company_key also hold products and brands, and "AI Engineer - Kimchi" at
# Cast AI or "AI Engineer - Facebook" at Meta is another job than "AI Engineer". Add only a name
# of the employer itself.
_TITLE_NAMES = {
    dedup.company_key(stored): names
    for stored, names in {
        "Visa": ("Visa Technology and Operations LLC", "Visa U.S.A. Inc."),
        "PwC": ("PricewaterhouseCoopers GmbH WPG",),
        "Akamai": ("Akamai Technologies, Inc.",),
        "Chime": ("Chime Financial, Inc",),
        "Crowe": ("Crowe LLP",),
        "General Motors": ("General Motors (GM)", "General Motors Company"),
        "Hyatt": ("Hyatt Hotels Corporation",),
        "IMC": ("IMC Trading",),
        "KPMG": ("KPMG AG Wirtschaftsprüfungsgesellschaft",),
        "Lululemon": ("Lululemon Athletica Inc.",),
        "Pinterest": ("Pinterest Engineering",),
        "SIGNAL IDUNA": ("SIGNAL IDUNA Krankenversicherung a. G.", "SIGNAL IDUNA Gruppe"),
        "Smartly.io": ("Smartly.io Solutions GmbH",),
        "TSMC": ("TSMC - Taiwan Semiconductor Manufacturing Company Limited",),
        "Amazon Web Services": ("Amazon Web Services (AWS)",),
        "Slalom": ("Slalom Consulting",),
        "Anduril": ("Anduril Industries",),
        "United Airlines": ("United",),
        "via Social Capital Resources": ("Social Capital Resources",),
        "via E-Solutions": ("E-Solutions, Inc.",),
        "via Selby Jennings": ("Selby Jennings",),
        "via Business Needs": ("Business Needs Inc",),
        "via Tech Junction": ("Tech Junction Ltd",),
        "via GamblingCareers.com": ("GamblingCareers.com",),
        "Aristocrat": ("Aristocrat Gaming",),
    }.items()
}


def title_names(stored: str | None) -> tuple[str, ...]:
    """The employer's other names that app/titles.py takes off the end of a title (HIR-1224),
    for the name stored on the job; empty for nearly every employer. Pure."""
    return _TITLE_NAMES.get(dedup.company_key(stored), ())


def _looks_like_slug(name: str) -> bool:
    return (
        bool(name) and " " not in name and name.isalnum() and (name.islower() or name[1:].islower())
    )


def _spellings(squashed: str, text: str) -> list[str]:
    """Every run of words in the text whose letters and digits, lower-cased, are exactly
    `squashed` ("Hudson River Trading" for "hudsonrivertrading"). Pure."""
    found: list[str] = []
    if len(squashed) < 2:
        return found
    tokens = list(_TOKEN.finditer(text or ""))
    for i, first in enumerate(tokens):
        acc = ""
        for tok in tokens[i : i + 6]:
            acc += _squash(tok.group())
            if acc == squashed:
                found.append(text[first.start() : tok.end()])
                break
            if not squashed.startswith(acc):
                break
    return found


def _best_spelling(squashed: str, text: str) -> str | None:
    """The spelling the text uses most for this name, when it is a proper one: it has a
    capital letter, and is in capitals only when every word is short (ABN AMRO, SAP), so a
    shouted heading does not become the name. Pure."""
    good = [
        s
        for s in _spellings(squashed, text)
        if any(c.isupper() for c in s) and (not s.isupper() or all(len(w) <= 4 for w in s.split()))
    ]
    return Counter(good).most_common(1)[0][0] if good else None


def fix_case(name: str, text: str | None) -> str:
    """A slug-looking name spelled as the posting spells it; any other name unchanged.
    A feed's slug can carry a short tail after the name ("Vinteden", "Coreweaveu"), so up
    to two trailing letters are tried off when the whole slug is not in the text; then a
    word a board glues on ("doordashusa", "Artefactlinkedin", HIR-721). Pure."""
    if not _looks_like_slug(name):
        return name
    squashed = _squash(name)
    for cut in (0, 1, 2):
        stem = squashed[: len(squashed) - cut]
        if len(stem) < 4 and cut:
            break
        found = _best_spelling(stem, text or "")
        if found:
            return found
    for tail in _SLUG_TAILS:
        stem = squashed[: -len(tail)]
        if squashed.endswith(tail) and len(stem) >= 4:
            found = _best_spelling(stem, text or "")
            if found:
                return found
    return name


def _board_code(name: str, text: str | None) -> str | None:
    """The employer a board's code stands for, when the code is the posting's employer name
    with a word glued on ("gleanwork" → Glean, "bjakcareer" → BJAK, "q2ebanking" → Q2,
    HIR-780): the name the posting's employer cues agree on, when the code starts with it
    and goes on. None for any other name. Pure."""
    if not _looks_like_slug(name):
        return None
    found = employer_in_text(text)
    squashed, short = _squash(name), _squash(found or "")
    if found and len(short) >= 2 and len(squashed) > len(short) and squashed.startswith(short):
        return clean_name(found)
    return None


# A number in front of the name in the posting ("Company: 360 Treasury Systems AG", 4108,
# HIR-780): the number is part of the name, though clean_name drops a feed's leading number
# ("020 Cisco Systems, Inc."). Only where the posting gives the number as part of the name:
# after an employer label ("Company:", "Employer:", "About", "at", "bei") or at the start of
# a line, and with the name ending in a legal form, punctuation, the end of the line or a
# scrape's glued next field ("AGDepartment"), never in a plain lower-case word. So a
# head-count is not read as a name ("Join over 500 Zalando engineers"). Not a year
# ("Since 2015 Acme"), and not a number starting with 0 as phone numbers and feed codes
# do ("(0800 KPMG JOB)", 777).
_NUMBER_BEFORE = (
    r"(?:(?:^|\n)[ \t]*|(?i:company|employer|unternehmen|arbeitgeber):[ \t]*"
    r"|(?<![\w])(?i:about|at|bei)[ \t]+)"
    r"(?!(?:19|20)\d\d\b)([1-9]\d+)[ \t]+"
)
_NAME_END = (
    r"(?:[ \t,]+(?i:" + "|".join(re.escape(f) for f in _LEGAL_FORMS) + r")\.?(?![a-z\d])"
    r"|(?=[ \t]*(?:[.,;:!?)]|\n|$))|(?=[A-Z]))"
)


def _with_number(name: str, text: str | None) -> str:
    """The name with the number the posting writes in front of it as part of the name
    ("Treasury Systems" → "360 Treasury Systems"); any other name unchanged. Pure."""
    if not text or not name or name[0].isdigit():
        return name
    m = re.search(_NUMBER_BEFORE + re.escape(name) + _NAME_END, text)
    return f"{m.group(1)} {name}" if m else name


def _linkedin_path(url: str | None) -> str:
    """The path of a LinkedIn link; "" for any other link. Pure."""
    return urllib.parse.urlsplit(url or "").path if _site_label(url) == "linkedin" else ""


def _site_label(url: str | None) -> str | None:
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    parts = [p for p in host.split(".") if p and p != "www"]
    if len(parts) < 2:
        return None
    label = parts[-2]
    if label in ("co", "com", "org", "net", "ac") and len(parts) >= 3:
        label = parts[-3]
    return label


def _trim(name: str) -> str:
    while True:
        rest = _GLUED_LABEL.sub("", name, count=1)
        if rest == name or rest.lower() not in _NAV_WORDS:
            break
        name = rest
    if " " in name:  # a one-word name ending so ("FastCompany") is the name itself
        name = _GLUED_TAIL.sub("", name)
    words = name.rstrip(".,'’").split()
    while len(words) > 1 and words[0].lower() in _OPENERS:
        words.pop(0)
    while len(words) > 1 and words[-1].lower() in _CONNECTORS:
        words.pop()
    return _GLUED_TWICE.sub(r"\1", " ".join(words))


# The words in front of a cue match that still belong to its heading: the word just before
# it, whatever its case, then any capitalised words before that, up to a full stop, comma or
# other mark ("See How Our", "our", HIR-1172).
_LEAD_IN = re.compile(r"(?:(?:[A-Z][\w&'’-]*[ \t]+)*[A-Za-z][\w&'’-]*[ \t]+)?$")


def _possessive(text: str, m: re.Match[str]) -> bool:
    """Whether a "powers the" match is about the poster's own thing: "Our", "Your", "Its",
    "Their" or "This" is one of its words ("See How Our Platform Powers the"), or one of the
    words in front of it ("our AI Platform", and "Our Award Winning Clinical AI Platform",
    where the five-word name starts after "Our"). A mark stops the words in front: "At Our
    Core, Plaid powers the" names Plaid (HIR-1172). Pure."""
    lead = _LEAD_IN.search(text, 0, m.start("name"))
    words = (lead.group(0) if lead else "").split() + m.group("name").split()
    return any(w.lower() in _POSSESSIVE_LEADS for w in words)


def employer_in_text(
    text: str | None, url: str | None = None, *, not_this: str | None = None
) -> str | None:
    """The employer a reposted posting names, or None. The link's site name wins when the
    text spells it out; then the name the employer cues agree on most, ties broken by how
    often the name appears. `not_this` (the reposter), other reposters, and job sites that list
    other companies' jobs (JOB_SITES, HIR-845) are never the answer. Pure."""
    text = text or ""
    skip = {dedup.company_key(not_this)} | set(REPOSTERS)
    label = _site_label(url)
    if label and label not in skip and label not in JOB_SITES:
        found = _best_spelling(label, text)
        if found:
            return found
    votes: Counter[str] = Counter()
    weak: Counter[str] = Counter()  # names only "X powers the" gives (HIR-1172)
    for cue in _CUES:
        powers = cue.pattern == _POWERS
        for m in cue.finditer(text):
            if powers and _possessive(text, m):
                continue  # "Our AI Platform powers the", "See How Our Platform …" (HIR-1172)
            name = _trim(m.group("name"))
            key = dedup.company_key(name)
            if name.lower() in _NOT_NAMES or key in skip | {""} or key in _not_employers():
                continue
            if name.lower().startswith("to be "):
                continue  # "Client: To Be Discussed Later" names nobody (HIR-1224)
            if _names_job_site(name):
                continue  # "one of Built In Boston's Best Places to Work" (HIR-845)
            if _names_reposter(name, skip) or is_confidential(name):
                continue  # "Empresa Confidencial is seeking" names nobody (3821, HIR-811)
            # Before the trim too: it drops "Our" from "Our Growing Company" (HIR-1081).
            if is_description(m.group("name")) or is_description(name):
                continue  # "Our AI Team is building" (HIR-963)
            if _starts_name(name, not_this):
                continue  # "Edison is hiring" (HIR-963)
            (weak if powers else votes)[name] += 1
    if not votes and not weak:
        return None
    return max(
        votes.keys() | weak.keys(),
        key=lambda n: (votes[n], weak[n], text.count(n), -len(n)),
    )


# A name that is a description, not a company (HIR-963): "Our AI Team is building a
# platform", "The Startup is building a robot", "A Stealth Startup is hiring". "Company"
# counts only after "a", "an", "our" or "your": "The Walt Disney Company" is a name.
# HIR-1081: the hyphenated "Start-up", and a person rather than a company ("the Employee's
# total compensation", "Each Team Member", "The Successful Candidate").
_GENERIC_TAILS = frozenset(
    (
        "team",
        "teams",
        "startup",
        "startups",
        "start-up",
        "start-ups",
        "client",
        "employee",
        "employees",
        "member",
        "members",
        "candidate",
        "candidates",
        # HIR-1172: "the Applicant's total compensation". Not "Associates" or "Hires": they
        # end real firms' names ("Smith & Associates").
        "applicant",
        "applicants",
        "associate",
        "colleague",
        "colleagues",
        "hire",
        "individual",
        "individuals",
    )
)
_GENERIC_LEADS = frozenset(("a", "an", "our", "your", "the"))


def is_description(name: str | None) -> bool:
    """Whether a cue match only describes the employer ("AI Team", "The Startup", "A
    Stealth Start-up", "A Leading Company", "Our Growing Company") or names a person ("the
    Employee"). Pass the name before _trim, which drops a leading "Our". Pure."""
    words = (name or "").lower().split()
    # A sentence's opener before "Our" ("Why Our Growing Company is hiring", HIR-1172).
    while len(words) > 1 and words[0] in _OPENERS - _GENERIC_LEADS:
        words.pop(0)
    if not words:
        return False
    if words[-1] in _GENERIC_TAILS:
        return True
    return words[-1] == "company" and words[0] in _GENERIC_LEADS - {"the"}


def _starts_name(name: str, reposter: str | None) -> bool:
    """Whether a cue match is only the first words of the reposter's own name ("Edison is
    hiring" on Edison Smart's posting, "At Durlston, we" on Durlston Partners', HIR-963):
    the recruiter calling itself by its short name. Pure."""
    if not reposter:
        return False
    mine = [w for w in (_squash(w) for w in name.split()) if w]
    theirs = [w for w in (_squash(w) for w in reposter.split()) if w]
    return 0 < len(mine) < len(theirs) and theirs[: len(mine)] == mine


# The words that join two names in one cue match ("TEKsystems and TEKsystems Global
# Services", "Equal Opportunity & PrivacyPragmatike").
_JOINERS = re.compile(r"\s+(?:&|and)\s+", re.IGNORECASE)


# Listed recruiters whose name is ordinary words, so that another company's name can end in it
# (HIR-1224): "Adaptive Solutions" in "E-Solutions", "Biotech Junction" in "Tech Junction". Only
# the whole name is theirs.
_WHOLE_NAME_ONLY = frozenset(
    dedup.company_key(n)
    for n in (
        "E-Solutions, Inc.",
        "Business Needs Inc",
        "Tech Junction Ltd",
        "Robotics Technologies",
        "Ethereum Technologies",
    )
)


def _names_reposter(name: str, skip: set[str]) -> bool:
    """Whether a cue match is the reposter after all (HIR-745): one of the names joined in
    it by "and" or "&" is a reposter ("About TEKsystems and TEKsystems Global Services"), or
    ends with one that the page's heading was glued onto ("PrivacyPragmatike is an Equal
    Opportunity Employer"), unless other companies' names end so (_WHOLE_NAME_ONLY). Pure."""
    endings = [r for r in skip - _WHOLE_NAME_ONLY if len(r) >= 5]
    for part in _JOINERS.split(name):
        key = dedup.company_key(part)
        if key in skip or any(key.endswith(r) for r in endings):
            return True
    return False


def employer_of(company: str | None, text: str | None, url: str | None = None) -> str | None:
    """The name to store as this posting's company (module docstring). Pure."""
    name = clean_name(company)
    if not name:
        return name
    marked = is_via(name)
    if marked:
        name = name[len(VIA) :]
    clipped, whole = CLIPPED_IN_LINK.get(dedup.company_key(name), (None, None))
    if clipped and re.search(rf"-at-{re.escape(clipped)}-\d+/?$", _linkedin_path(url)):
        name = whole
    also_hires = dedup.company_key(name) in ALSO_HIRES and bool(
        _spellings(_squash(name), text or "")
    )
    if is_reposter(name) and not also_hires:
        found = employer_in_text(text, url, not_this=name)
        if found and _is_named_recruiter(found, text):
            # The name the posting gives is a recruiter's own, hiring for a client it does not
            # name ("Searchability is working with a … They're looking for"), HIR-804: it is
            # marked, never shown as the employer.
            return VIA + _via_name(clean_name(found), text)
        if found:
            return clean_name(found)
        return VIA + _via_name(name, text)
    if is_confidential(name):
        found = employer_in_text(text, url, not_this=name)
        return clean_name(found) if found else UNNAMED
    owner = PRODUCT_OF.get(dedup.company_key(name))
    if owner and _spellings(_squash(owner), text or ""):
        return owner
    site, parent = DEPARTMENT_OF.get(dedup.company_key(name), (None, None))
    if site and _site_label(url) == site:
        return parent
    if (
        recruits_for_unnamed_client(text)
        or _calls_itself_a_recruiter(name, text)
        or _calls_itself_the_agency(name, text)
    ):
        return VIA + _via_name(name, text)
    opening = _OPENS_HIRING.match(text or "")
    if opening and dedup.company_key(name) in BORROWED_NAMES:
        hires = employer_in_text(opening.group(), not_this=name)
        if hires:
            return clean_name(hires)
    found = fix_case(name, text)
    if found == name:
        found = _board_code(name, text) or _with_number(name, text)
    # A stored "via X" stays a mark when nothing names another employer: the same recruiter
    # without its mark is never the answer (HIR-775 follow-up, job 1000 "via Futuri GmbH").
    if marked and dedup.company_key(found) == dedup.company_key(name):
        return VIA + name
    return found


def without_legal_form(name: str) -> str:
    """The name without the legal forms at its end ("Databricks, Inc." → "Databricks",
    "Foo GmbH & Co. KG" → "Foo"). A name that is nothing but a legal form stays. Pure."""
    s = name.strip()
    while True:
        # The stop a legal form leaves behind goes with it ("Quantum Technologies. LLC").
        cut = _LEGAL_TAIL.sub("", s).rstrip(" ,&-.")
        if cut == s or not cut:
            return s
        s = cut


@lru_cache(maxsize=65536)
def name_key(name: str | None) -> str:
    """The key under which spellings of one employer are gathered to pick the name shown
    (HIR-721): dedup.company_key, after a trailing "Systems" or "Global" is dropped, so
    "Adobe Systems" and "Accenture Global" are compared with "Adobe" and "Accenture".
    Whether the word goes from the name shown is shown_names' call. Empty means blank."""
    words = without_legal_form(name or "").split()
    while len(words) > 1 and words[-1].lower().strip(",.") in _NAME_TAILS:
        words = without_legal_form(" ".join(words[:-1]).rstrip(" ,&-")).split()
    return dedup.company_key(" ".join(words))


def _times_written(phrase: str, texts: list[str]) -> int:
    """How often the texts write `phrase` exactly so, letter case included, as whole words."""
    pattern = re.compile(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)")
    return sum(len(pattern.findall(t)) for t in texts)


def shown_names(spellings: dict[str, int], texts: Iterable[str] = ()) -> dict[str, str]:
    """The name shown for each spelling of one employer stored under several (HIR-703).

    `spellings` maps each spelling to how many jobs carry it; all share one name_key. `texts` are those jobs' postings. Each spelling loses its legal form
    ("Reply AG" → "Reply"), then a trailing branch or country word, but only where another
    spelling already is the shorter name ("Reply Group" → "Reply" because "Reply" is
    stored; a lone "Tenth Revolution Group" keeps its "Group"; "Adobe Systems" → "Adobe"
    because "Adobe" is stored, while a lone "EPAM Systems" keeps its "Systems", HIR-721).

    Then one name wins, and only some spellings take it; the rest keep their own, less
    the tail. A spelling is never re-cased toward capitals or lower case, and a spelling
    written another way with its own capitals is never rewritten:

    - The winner is a name in mixed case ("Reply", "NEURA Robotics", "SThree"), ranked by
      how the postings write it: the times they write the whole name exactly so and the
      words that differ only in case from another spelling ("NEURA" in "NEURA Gym"),
      counted together; then the whole name alone; then a capital inside a word
      ("SThree", "myBridge"); then the most jobs. A tie has no winner. Only when
      every spelling is in plain capitals or lower case can one of those win, and then
      only if the postings write it so ("n8n" over "N8N").
    - A spelling in plain capitals or lower case takes the winner when it has the same
      letters, unless the postings write it more often than the winner: "REPLY" becomes
      "Reply", "UFORCE" "Uforce", but "NVIDIA", "voize", "adjoe", "DYMATRIX" and the
      lower-case "dexter health" its postings use stay as they are.
    - A spelling in mixed case takes the winner only when it differs from it in letter
      case alone ("Mybridge" → "myBridge", "Neura Robotics" → "NEURA Robotics"); one that
      differs in spaces keeps its own ("JPMorganChase", "PaloAlto Networks").
    - A URL slug, one lower-case word that is another spelling without its spaces
      ("alexanderthamm"), never wins and takes the winner.
    - A name in capitals of short words, as a bank or a brand writes its initials ("ABN
      AMRO"), wins over the same letters in mixed case when the postings write it and
      never write the mixed one ("Abn Amro", a board's capitalising), HIR-721. A longer
      word in capitals ("DYMATRIX") does not: there the mixed spelling keeps its own.

    A single spelling is returned as it is, legal form and all. Pure."""
    if len(spellings) <= 1:
        return {s: s for s in spellings}
    texts = [t for t in texts if t]
    bare: dict[str, str] = {s: without_legal_form(s) for s in spellings}
    lower_forms = {f.lower() for f in bare.values()}

    def shorten(form: str) -> str:
        words = form.split()
        while len(words) > 1 and words[-1].lower().strip(",()") in _BRANCH_WORDS:
            shorter = without_legal_form(" ".join(words[:-1]).rstrip(" ,&-"))
            if shorter.lower() not in lower_forms:
                break
            words = shorter.split()
        return " ".join(words)

    own = {s: shorten(bare[s]) for s in spellings}
    jobs: Counter[str] = Counter()
    for s, n in spellings.items():
        jobs[own[s]] += n
    if len(jobs) == 1:
        return own

    names = list(jobs)

    def plain(name: str) -> bool:
        return name.isupper() or name.islower()

    def slug(name: str) -> bool:
        return (
            " " not in name
            and name.islower()
            and any(" " in o and _squash(o) == _squash(name) for o in names)
        )

    def case_words(name: str) -> int:
        """Times the postings write the words of `name` that another spelling has in
        other letter case ("NEURA" against "Neura")."""
        others = {w for o in names if o != name for w in o.split()}
        return sum(
            _times_written(w, texts)
            for w in name.split()
            if any(o != w and o.casefold() == w.casefold() for o in others)
        )

    def inner_capital(name: str) -> bool:
        return any(
            any(c.islower() for c in w) and any(c.isupper() for c in w[1:]) for w in name.split()
        )

    written = {n: _times_written(n, texts) for n in names}

    def evidence(name: str) -> tuple[int, int, bool, int]:
        # The whole name and its words in dispute count together, so one repost that
        # rewrites the name ("Neura Robotics Gmbh is hiring", 3069) does not outweigh the
        # employer's own postings writing "NEURA" a dozen times (HIR-721 follow-up).
        votes = written[name] + case_words(name)
        return (votes, written[name], inner_capital(name), jobs[name])

    candidates = [n for n in names if not slug(n)]

    def initials(name: str) -> bool:
        return name.isupper() and all(len(w) <= 4 for w in name.split())

    def outwritten(name: str) -> bool:
        """A mixed spelling the postings never write, beside initials they do write."""
        return written[name] == 0 and any(
            initials(p) and written[p] > 0 and _squash(p) == _squash(name) for p in candidates
        )

    mixed = [n for n in candidates if not plain(n) and not outwritten(n)]
    pool = mixed or [n for n in candidates if written[n] > 0]
    ranked = sorted(pool, key=evidence, reverse=True)
    if not ranked or (len(ranked) > 1 and evidence(ranked[0]) == evidence(ranked[1])):
        return own
    winner = ranked[0]

    def takes_winner(name: str) -> bool:
        if name == winner:
            return True
        if slug(name):
            return _squash(name) == _squash(winner)
        if plain(name):
            return _squash(name) == _squash(winner) and written[name] <= written[winner]
        return name.casefold() == winner.casefold()

    return {s: winner if takes_winner(own[s]) else own[s] for s in spellings}


def _is_mark(name: str | None) -> bool:
    return not name or is_via(name) or name == UNNAMED


def _employer_names(conn: sqlite3.Connection) -> list[dict]:
    """{"id", "old", "new", "title", "text"} for every live stored job, "new" as employer_of
    gives it. Retired duplicate copies (`duplicate_of` set, HIR-591) are left out."""
    has_dup = any(r[1] == "duplicate_of" for r in conn.execute("PRAGMA table_info(job)"))
    where = "company IS NOT NULL AND duplicate_of IS NULL" if has_dup else "company IS NOT NULL"
    urls_by_job: dict[int, list[str]] = defaultdict(list)
    for s in conn.execute(
        "SELECT job_id, url FROM job_source WHERE url IS NOT NULL ORDER BY id"
    ).fetchall():
        urls_by_job[s["job_id"]].append(s["url"])
    out = []
    for r in conn.execute(
        f"SELECT id, company, title, description_text FROM job WHERE {where} ORDER BY id"
    ).fetchall():
        new = None
        for url in urls_by_job.get(r["id"]) or [None]:
            new = employer_of(r["company"], r["description_text"], url)
            if not is_via(new) and new != UNNAMED:  # read off this link's posting
                break
        out.append(
            {
                "id": r["id"],
                "old": r["company"],
                "new": new,
                "title": r["title"],
                "text": r["description_text"],
            }
        )
    return out


def renames(conn: sqlite3.Connection) -> list[dict]:
    """Pure read: {"id", "old", "new", "title"} for every live job whose name would change.

    First each job's name as employer_of gives it; then, where one employer ends up under
    several spellings name_key counts as one ("REPLY", "Reply", "Reply Group";
    "Adobe Systems" and "Adobe", HIR-721), every job of it gets the name
    shown_names picks from how its postings write it (HIR-703, HIR-795)."""
    named = _employer_names(conn)
    groups: dict[str, dict[str, int]] = {}
    texts: dict[str, list[str]] = {}
    for r in named:
        if _is_mark(r["new"]):
            continue
        key = name_key(r["new"])
        g = groups.setdefault(key, {})
        g[r["new"]] = g.get(r["new"], 0) + 1
        texts.setdefault(key, []).append(r["text"] or "")
    shown = {key: shown_names(g, texts[key]) for key, g in groups.items()}
    out = []
    for r in named:
        new = r["new"] if _is_mark(r["new"]) else shown[name_key(r["new"])][r["new"]]
        if new and new != r["old"] and dedup.company_key(new):
            out.append({"id": r["id"], "old": r["old"], "new": new, "title": r["title"]})
    return out
