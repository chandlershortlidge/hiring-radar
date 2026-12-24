"""Read the pay a posting states, by fixed rules, when the facts reading leaves it empty (HIR-689).

Does: find every amount of money written in a posting ("64.000 - 104.000 €",
"Salaris: €4500 - €5500", "€43,000.00 to €60,500.00", "EUR 113,000 - EUR 141,251",
"€195,750 EUR", "$90K", "120,000 - 130,000 euro"), and return one salary {min, max, currency, period} with the
sentence that states it, but only when the posting's money says one thing. A line that
holds only the figures is read with its label on the line above ("Salary Range:" then
"$95,770.00 - $133,630.00"; "Minimum Pay Range" / "Maximum Pay Range" lines; a range in
brackets alone under the job title, HIR-781).

Does NOT: choose. A posting with two different pay figures (one per level, one per
region, a range plus a higher "up to" figure, a salary plus a bonus) returns None: picking
one of them is the model's job (app/job_facts.py, which is told the job's location), and a
rule that picked would be guessing. Nor does it read pay with no currency sign or code,
with one exception: a yearly range that calls itself base pay or salary, in a posting that
states no other pay, on a job whose every place is in the US, is US dollars ("200K–300K base
at Senior level", HIR-1002, job 4374; _read_unsigned).

Invariants (tests/test_pay_text_properties.py):
  - The returned quote is a piece of the posting text, character for character, so it
    passes the facts reading's own check that every fact is quoted from the posting.
  - min <= max, both positive; min is None only for "up to X" (HIR-570). A floor with no
    ceiling ("$90K+", "from €60,000", "starts at", "over €60,000", "€60,000 or more",
    "Minimum salary: $120,000", "Mindestgehalt:", HIR-923) is never stored: the facts table
    holds a top figure or both, never a bottom figure alone.
  - Every money amount in the posting is part of a sentence that names pay (salary,
    Gehalt, salaris, compensation, ...) and nothing else money-like (bonus, equity,
    budget, ...), and all such sentences read the same salary. Otherwise None, except
    for the kinds of money below that state no salary (HIR-808, HIR-822), and except
    that a salary tied to a narrower place than the others wins ("In California, ..."
    over "The U.S. pay range ..." on a San Jose job, HIR-771 follow-up).
  - Base pay only, for this job's place, both ends read (HIR-689 round 1): a sentence that
    says the figure includes variable pay, an incentive or "total cash/compensation" gives
    None; so does one that names a place (city, state, country) none of the job's places
    is in or contains; so does one labelled with a pay zone ("Zone 1 Pay Range", "Zone A:",
    "US Zone 1", HIR-827) without naming cities or US states that cover every place of the
    job; and so does one figure whose range goes on past what could be read
    ("$193,461.00 to $1…"): it is never stored as both ends.
  - Extras listed after the figures with "+" or "plus" and no figure of their own (equity,
    stock, options, bonus, benefits: "€80k - €120k base + meaningful equity") come on top
    of base pay and do not count as money of another kind (HIR-746, job 3791). Commission,
    OTE, variable or incentive pay, a total or "including" in that tail still give None.
    The same holds for extras after ", with", incentives included ("$250,800–$286,200, with
    performance-based incentives", HIR-822, job 4091).
  - A line that is only a place, one range and a bonus as a percentage on top ("US: $183000 -
    $265000 (USD) + 20% bonus target + equity + benefits", HIR-940, Google's postings) gives
    the range as base pay, with no pay word needed, when every one of the job's places fits
    the place named. Any other wording of a bonus with a figure gives None as before.
  - "TC" is total compensation: a figure called that, anywhere in the posting, is never
    base pay (HIR-940, job 2979: "£750k+ TC", then "Up to £750k+").
  - A figure called OTE / on-target earnings, or said to include commission, in its own
    sentence or the one right after ("listed above (including base salary and
    commission)"), gives None (HIR-722, job 3680). So does one labelled "total (cash)
    compensation" there (HIR-771, job 3842), unless its own sentence calls it base salary
    or base pay ("part of total compensation" around a base figure keeps it). In the
    sentence after, that wording counts only when it speaks of the figure ("This range is
    total cash compensation"), not of other roles' pay.
  - In the money of one of the job's places (follow-up, job 1593): USD on a job whose
    only place is London, Berlin or Remote (EU) gives None, as does EUR on a US-only job.
  - The quote is the sentence the figures were read from, or the words around them when
    the sentence is long: it always holds the figures.
  - A figure with no pay word counts only as a repeat of the salary another sentence states
    ("Compensation: €45K – €58K", then "- • €45K – €58K"): the same figures add nothing,
    other figures give None (HIR-808, job 279). A sentence whose only money is a one-off
    sign-up bonus or a perk in kind ("Sachbezug"), naming no salary, states no salary and
    blocks none (HIR-808, jobs 4149, 297). A money emoji names pay ("💶 78.000€ – 88.000€").
  - Company money (every amount in millions or billions) and a perk budget under 10,000 (home
    office, learning, phone, ...) in a sentence with no pay word state no salary and block
    none (HIR-822, jobs 2587, 1587, 1219). With a pay word they give None, as before.
  - A yearly figure below 10,000 is no salary ("USD 121, per year", job 4209, HIR-822). Nor
    is one below 1,000 a month, except in a posting for an intern or trainee, or below 5 an
    hour (HIR-924).
  - Extra pay that is not a salary (on-call, overtime, shift differential, a 13th month,
    Urlaubsgeld or Weihnachtsgeld, a referral award) is money of another kind: a sentence
    naming it gives None, unless it comes after the figures with "+" or "plus" and no
    figure of its own ("$25 per hour plus overtime pay"), HIR-924.
  - What past placements were paid, in a training company's marketing ("Job offers of $95k
    to $154k", "salaries often ... after successful completion", "our graduates earn"), is
    not this job's pay: it gives None (HIR-812, job 3881).
  - Period: the figures' own word ("pro Jahr", "per month", "/hour", "Jahresgehalt:") when
    their clause has one (HIR-922). A time word elsewhere in the sentence ("plus a monthly
    team event", "an hour from Berlin", "npm") counts for an hour only under 1,000 and for a
    month only under 20,000; a figure of 20,000 or more per month or per hour gives None.
    With no word, by size, which leaves one reading in these currencies: a top figure of
    20,000 or more is a year, an amount of 1,000 to 9,999 is a month (no full-time job is
    paid that a year, nobody quotes that an hour). Anything else with no word is None.
"""

import re
import unicodedata
from dataclasses import dataclass

CURRENCY = {"€": "EUR", "EUR": "EUR", "$": "USD", "USD": "USD", "US$": "USD", "£": "GBP",
            "GBP": "GBP", "CHF": "CHF"}  # fmt: skip
# Codes for money we do not store. They still count as money: a posting listing CAD and
# EUR pay has two figures, not one.
FOREIGN = ("CAD", "AUD", "NZD", "SGD", "INR", "JPY", "SEK", "NOK", "DKK", "PLN", "CZK")

_CODE = r"(?:EUR|USD|GBP|CHF|" + "|".join(FOREIGN) + r")"
# One amount: an optional currency before, the number, an optional k, an optional "+",
# an optional currency after. "CA$" / "A$" is a foreign dollar.
# "+" is a floor ("$90K+", "90.000€+"), unless it stands apart and extras follow it ("€90k +
# equity", HIR-746). One touching the figure or its trailing currency is a floor whatever
# follows: "$150K+ Bonus" and "90.000€+ Bonus" are minimums with a bonus on top (HIR-895,
# HIR-1176).
_PLUS = (
    r"\+|\s\+(?!\s*(?:(?i:meaningful|generous|significant|competitive|attractive|annual|performance|discretionary)\s+)?"
    # (in any case: "£165,000 + Bonus + Equity", job 2126, HIR-822)
    r"(?i:equity|stock|options|esop|vsop|bonus|benefits|rsus?|shares)\b)"
)
_AMOUNT = re.compile(
    r"(?P<pre>(?:[A-Z]{1,2}\$|US\$|\$|€|£)|\b" + _CODE + r"\b)?\s?"
    r"(?P<num>\d(?:[\d.,]*\d)?)"
    r"(?P<k>\s?[kK](?![A-Za-z]))?"
    r"(?P<plus>" + _PLUS + r")?"
    r"(?:\s?(?P<post>€|£|\$|\b" + _CODE + r"\b|\b(?i:euros?)\b)(?P<post_plus>\+)?)?"
)
# What may stand between the two ends of a range.
_BETWEEN = re.compile(r"\s*(?:-|‐|‑|‒|–|—|―|−|to|bis|tot|and|und|en)\s*", re.I)
_UP_TO = re.compile(r"(?:up\s+to|bis\s+zu|tot\s+maximaal|maximum|maximal|max\.?)\s*:?\s*$", re.I)
_FLOOR = re.compile(
    r"(?:\b(?:from|starting\s+at|starts\s+at|at\s+least|minimum(?:\s+of)?|min\.?|ab|vanaf"
    r"|mindestens"
    # "over €60,000", "upwards of $90K", "in excess of", "no less than" (HIR-923)
    r"|over|above|upwards\s+of|in\s+excess\s+of|(?:no|not)\s+less\s+than|more\s+than"
    r"|über|mehr\s+als|meer\s+dan|minimaal)\s*:?"
    # "≥", ">", ">=" as a floor, but not arrows ("->", "=>", ">>") or HTML tags ("<b>") (HIR-1175)
    r"|≥|(?<![-–—=>\w\"'/])>=?"
    # a label that names the figure a minimum: "Minimum salary: $120,000", "Minimum salary of
    # €60,000", "The minimum salary for this role is €60,000", "Minimum base salary:", a lone
    # "Minimum Pay Range" line, "Salary floor:", "Mindestgehalt:", "Das Mindestgehalt beträgt
    # 60.000 €" (HIR-923, HIR-1176)
    r"|\b(?:minimum|min\.?)\s+(?:(?:annual|yearly|monthly|hourly|base|gross|starting)\s+)*"
    r"(?:salary|pay|compensation|wage|rate)(?:\s+range)?"
    r"(?:\s+(?:for\s+(?:this|the)\s+(?:role|position|job)|offered))?"
    r"(?:\s+(?:is|of|starts?\s+at))?\s*:?"
    r"|\b(?:salary|pay|compensation|wage)\s+floor(?:\s+is|\s+of)?\s*:?"
    r"|\bmindest\w*(?:gehalt|lohn|vergütung|verguetung|entgelt)"
    r"(?:\s+f(?:ü|ue)r\s+(?:diese[ns]?|die)\s+(?:position|stelle|rolle))?"
    r"\s*:?(?:\s*(?:von|betr(?:ä|ae)gt|liegt\s+bei|ist))?)\s*$",
    re.I,
)
# The same said after the figure: "€60,000 or more", "$90K or higher", "£60,000 upwards",
# "€60,000 minimum", "€60,000 (minimum) per year", "€60,000 gross per year or more",
# "€60.000 per jaar of meer", "60.000 € oder mehr" (HIR-923, HIR-1176). Ambiguous branches
# ("and up", "and over/above", "minimum", "und mehr") are guarded so a following perk or count
# ("minimum 30 days holiday", "and up to 30 days holiday", "and over 20 days holiday", "und
# mehr Urlaub") is not misread as a salary floor, while real floors ("$120,000 or more
# commensurate with experience") stay floors (HIR-1175).
_FLOOR_AFTER = re.compile(
    r"(?:\s+(?:gross|brutto|net|netto|base))?"
    r"(?:\s*(?:/|per|a|an|pro|im)\s*(?:year|yr|annum|jahr|jaar|month|monat|maand|hour|stunde|uur)\b\.?)?"
    r"(?:\s+(?:gross|brutto|net|netto|base))?"
    r"\s*,?\s*(?:or\s+(?:more|higher|above|over|greater)\b"
    r"|and\s+(?:upwards|higher)\b"
    r"|and\s+up\b(?!\s+to\b)"
    r"|and\s+(?:above|over)\b(?!\s+\d)"
    r"|upwards\b"
    r"|(?:minimum\b|min(?:\.|(?![a-z.])))(?!\s+(?:of\s+)?\d)"
    r"|\(\s*(?:minimum|min\.?|or\s+more|or\s+higher|and\s+up|oder\s+mehr|of\s+meer)\s*\)"
    r"|oder\s+mehr\b"
    r"|und\s+mehr\b(?!\s+(?:urlaub\w*|ferien|freizeit|tage\w*|benefits?|flexibilit\w*|\d))"
    r"|of\s+meer\b|of\s+hoger\b|en\s+hoger\b)",
    re.I,
)

# One figure that is the start of a range the reader could not pair ("$193,461.00 to $1…",
# "between €60,000" with no second figure): never read as a single figure (HIR-689 round 1).
_RANGE_OPEN = re.compile(r"(?:between|zwischen|tussen|range\s+(?:of|from))\s*$", re.I)
_RANGE_GOES_ON = re.compile(r"\s*(?:-|‐|‑|‒|–|—|―|−|to\b|bis\b|tot\b|and\b|und\b|en\b)", re.I)

PAY_WORDS = re.compile(
    r"salar|gehalt|vergütung|verguetung|entgelt|salaris|loon|\bcompensation|\bpay\b|\bpaid\b"
    r"|\bwage|\blohn|base\b"
    # "Expected hiring range for this position is $129,808 - $206,399" (job 4200, HIR-822)
    r"|\bhiring\s+range"
    # a money emoji used as the pay label ("💶 78.000€ – 88.000€ / Jahr", job 293, HIR-808)
    r"|💶|💵|💷|💰",
    re.I,
)
# A sentence whose only money is a one-off sign-up bonus ("a sign-up bonus of 500 GBP gross
# (paid with your first payroll) to set up your home office", job 4149) or a perk in kind
# ("50 € monatlichen steuerfreien Sachbezug", job 297) states no salary, so it neither gives
# one nor blocks the one another sentence states (HIR-808). Only when it names no salary:
# "Salary €70k plus a €10k signing bonus" still gives None, as before.
ONE_OFF = re.compile(r"\b(?:sign(?:ing|[- ]?up|[- ]?on)|welcome|joining)[- ]bonus|sachbezug", re.I)
# Company money: an amount in millions or billions ("$500 million in funding", "our $3B
# Series G", "$14.2 million in annual benefits") is never a salary (HIR-822, jobs 2587, 3314,
# 3187). Looked for right after the amount; a lower-case "m" only when it touches the number.
_SCALE = re.compile(r"\s?(?i:millions?|billions?|trillions?|mio|mrd|milliarden?)\b"
                    r"|\s?(?:M|MM|B|bn|mn)\b|m\b(?!/)")  # fmt: skip
# A perk budget: a thing an employer pays for, and the word for the money it gives ("a personal
# budget of up to €540 for home workplace furniture", "learning budget (starting at €3,000)",
# "Remote work reimbursement: Up to $85/month for mobile and internet"; HIR-822, jobs 1587,
# 1157, 1219). Both words are needed: "Budget: €80,000 - €100,000" alone may be the pay.
_PERK_MONEY = re.compile(r"budget|stipend|allowance|reimburs|zuschuss|voucher", re.I)
_PERK_THING = re.compile(
    r"home[- ](?:office|workplace)|workplace|workstation|furniture|equipment|learning|training"
    r"|education|professional\s+development|conference|weiterbildung|\bmobile\b|\bphone\b"
    r"|internet|well-?being|wellness|\bgym\b|fitness|commut|\btravel|\blunch|\bmeals?\b",
    re.I,
)
# A stipend or allowance paid to interns or trainees, or an hourly rate, is their pay, not a
# perk: "Interns receive a stipend of $8,000 per month plus a travel allowance" (HIR-895).
# Only a stipend or allowance: an interns' home office budget is still a perk, and company
# money ("$2 billion in payments per hour") is never pay. A named perk stipend/allowance
# ("wellness stipend", "home office stipend", "lunch allowance") offered to general staff or
# below MONTH_MIN is still a perk (HIR-1175).
_STIPEND = re.compile(r"stipend|allowance", re.I)
_PERK_STIPEND = re.compile(
    r"(?:" + _PERK_THING.pattern + r")\w*[\s-]+(?:stipend|allowance)\b", re.I
)
_TRAINEE_PAY = re.compile(
    r"\bintern(?:s|ship)?\b|\btrainees?\b|praktik|werkstudent|\bworking\s+students?\b", re.I
)
_HOURLY_PAY = re.compile(r"\bhourly\b|\bper\s+hour\b|\ban\s+hour\b|/\s?(?:hour|hr|h)\b", re.I)
_GENERAL_STAFF = re.compile(r"\b(?:employees?|staff|team\s+members?|everyone|full[- ]time)\b", re.I)
# Words that make it more than a perk: the sentence is then read as before.
_PERK_NOT = re.compile(r"bonus|equity|stock|\brsu|commission|\bote\b|incentive|variable", re.I)
# A perk named with no figure before the salary of the same sentence ("wellbeing budget, and
# various perks, along with competitive salary ranges from €50,000 to €110,000", job 4259,
# HIR-822). The salary word must stand between the perk and the first figure.
_PERK_BARE = re.compile(
    r"\b(?:well-?being|wellness|learning|training|education|home[- ]office|travel)\s+"
    r"(?:budget|stipend|allowance)\b(?=[^\d$€£]*\b(?:salary|salaries)\b)",
    re.I,
)
SALARY_NAMED = re.compile(
    r"salar|gehalt|vergütung|verguetung|entgelt|salaris|loon|\bcompensation|\bwage|\blohn"
    r"|base\b",
    re.I,
)
# Holiday and Christmas money (HIR-924). Often named beside a salary as not included in it
# ("salary range excluding 8% holiday pay is: €53.900—€72.900", job 1157; "zzgl. Urlaubsgeld"):
# that mention, with no figure of its own, is dropped before NOT_PAY judges the sentence
# (_without_holiday_beside): after every figure, exclusion mentions always drop and additive
# mentions drop only when no inclusion word stands after the figures ("including base salary
# and Christmas bonus" stays refused); before a figure, only exclusion mentions drop, and only
# when all figures are a year's salary (20,000+ or yearly in their clause) and still called
# pay without it. In every other position the mention stays so "bonus", "allowance" and
# holiday-pay labels are never stripped.
_HOLIDAY_MONEY = (
    r"urlaubsgeld|weihnachtsgeld|\burlaubs-|\bweihnachts-"
    r"|\b(?:holiday|christmas|xmas)\s+(?:pay|money|allowance|bonus)\b"
)
_HOLIDAY_BESIDE = re.compile(
    r"(?:(?P<excl>\bexcl\w*\.?|\bexkl\w*\.?|\bnot\s+including|\bwithout|\bohne)"
    r"|\bzzgl\.?|\bzuzüglich|\bplus|\+|\band|\bund|\bsowie)"
    r"\s+(?:(?:an?|the|\d+(?:[.,]\d+)?\s?%)\s+)?"
    r"(?:" + _HOLIDAY_MONEY + r")"
    r"(?!\s*(?::|\d|[$€£]|\b(?:je|of|von|in\s+h(?:ö|oe)he\s+von|amounting\s+to)\b))",
    re.I,
)
_HOLIDAY_INCL = re.compile(r"\binclu(?:d\w*|sive|sief)\b|\binkl\w*\.?|\bincl\w*\.?", re.I)
# Money that is not base pay, or pay that says it holds more than base: a figure "including
# base and variable compensation", a "total cash" range with an incentive share (HIR-689
# round 1: Tenstorrent, Siemens). The stored salary is base pay.
NOT_PAY = re.compile(
    r"bonus|budget|stipend|allowance|equity|stock|\brsu|\bote\b|on-target|commission|signing"
    r"|sign-on|relocation|revenue|funding|raised|valuation|million|billion|\bmio\b|zuschuss"
    r"|prämie|praemie|reimburs|discount|zuschlag|voucher|per employee"
    r"|variable|incentive|total\s+cash|total\s+(?:target\s+)?comp(?:ensation)?\b|total\s+rewards?"
    r"|\bTTC\b|(?-i:\bTC\b)|\bOTE\b|profit[- ]shar"
    # round 2: target pay (on-target earnings), commission, all-in packages
    r"|zielgehalt|zieleinkommen|provision|total\s+package|all[- ]in\b"
    # round 3: total and target pay in German, more package wordings, Dutch holiday pay
    r"|gesamtverg(?:ü|ue)tung|zielverg(?:ü|ue)tung|on\s+target\s+earnings|salary\s+package"
    r"|all[- ]inclusive|inclusief\s+vakantiegeld"
    # HIR-746 follow-up (job 2863): any pay "package" is a total, not base pay ("Salary:
    # package of up to $1,000,000", "compensation package of ...")
    # A "benefits package" beside the salary is the benefits, not the pay (HIR-771 follow-up,
    # job 3012: "a competitive salary ranging from $151,200 to $184,800 per year, along
    # with a comprehensive benefits package").
    r"|(?<!benefits )(?<!benefit )\bpackages?\b"
    # HIR-812 (job 3881): what past placements were paid, in a training company's marketing,
    # is not this job's pay ("helped thousands of candidates land full-time jobs ... with Job
    # offers of $95k to $154k", "salaries often $95k–$154k after successful completion",
    # "our graduates earn")
    r"|\bjob\s+offers?\s+of\b|\bafter\s+(?:(?:the|a|your|successful)\s+)*(?:program(?:me)?\s+|course\s+|training\s+|bootcamp\s+)?completion\b"
    r"|\b(?:graduates|alumni|placements?)\s+(?:typically\s+|often\s+|have\s+)?(?:earn|earned|land|landed|receive|received|make|made)\b"
    # HIR-924: extra pay that is not a salary ("On-call pay: €500 per month", "Overtime pay:
    # $60 per hour", "Shift differential pay of $3 per hour", "13th month salary: €5,000",
    # "Urlaubsgeld und Weihnachtsgeld: je 1.500 €", "Referral award: $5,000")
    r"|\bon[- ]call\b|rufbereitschaft|bereitschafts(?:dienst|zulage|verg|pauschale|geld)"
    r"|\bovertime\b|(?:ü|ue)berstunden|\boveruren\b"
    r"|\bshift\s+(?:differential|premium|allowance|pay)|schichtzulage"
    r"|\b(?:1[34](?:th|de|e|\.)|thirteenth|fourteenth|dreizehnt\w*|vierzehnt\w*|dertiende|veertiende)[\s-]*(?:month|monats|maand|salary|gehalt|salaris)"
    r"|" + _HOLIDAY_MONEY + r"|\breferral\s+(?:award|bonus|reward|fee|payment)s?\b",
    re.I,
)
# Pay that is a total with commission, not base pay (HIR-722, job 3680): "£80,000 - 125,000
# OTE", "on-target earnings", "(including base salary and commission)". Checked on the pay
# sentence and on the sentence right after it, where postings often say what the figure
# "listed above" holds (states_total_pay). Narrower than NOT_PAY on purpose: a next
# sentence that only mentions a bonus or equity on top of base does not make base a total.
TOTAL_PAY = re.compile(
    r"\bOTE\b|\bon[- ]target\b|\binclu(?:d\w*|sive\s+of)\b[^.]{0,80}?\bcommission", re.I
)
# A figure labelled "total cash compensation" or "total compensation" includes bonus, so it
# is not base pay either (HIR-771, job 3842: "Total Cash Compensation Range: $185,000 –
# $235,000 per year"). Narrower than NOT_PAY too: "part of (our) total compensation" and a
# "total compensation package" describe the whole offer around a base figure, and a pay
# sentence that calls its own figure base salary or base pay keeps it ("The base salary is
# $X - $Y. Base salary is one part of total compensation."; states_total_pay).
TOTAL_COMP = re.compile(
    r"(?<!part of )(?<!part of the )(?<!part of our )(?<!part of your )"
    r"\btotal\s+(?:target\s+)?(?:cash\s+)?comp(?:ensation)?\b(?!\s+packages?\b)",
    re.I,
)
# A band or figure stated to cover base and equity together (HIR-1061, job 428:
# "$180,000 – $400,000 USD annually (reflecting a wide band across base and equity
# depending on experience)"), or explicitly "including/inclusive of equity". Checked on the
# quote/pay sentence itself, and on the next sentence only when it points back to the
# figures (_POINTS_BACK), so "+ equity" / "plus equity" on top of base and general package
# descriptions in a following sentence ("total compensation, which also includes ... equity")
# stay base pay.
_EQUITY_KIND = r"(?:equity|stock(?:\s+options)?|rsus?|shares)"
_EQUITY_TOTAL = re.compile(
    r"\bbase(?:\s+(?:salary|pay))?(?:\s*,\s*(?:annual\s+)?bonus(?:es)?)?,?\s+(?:and|&)\s+"
    r"(?:(?:early[- ]stage|meaningful|generous|competitive)\s+)?" + _EQUITY_KIND + r"\b"
    r"|(?<!also\s)\binclu(?:ding|sive\s+of)\b[^.]{0,60}?\b" + _EQUITY_KIND + r"\b"
    r"|\b(?:range|band|figure|amount|salary|pay)\s+includes?\b[^.]{0,60}?\b" + _EQUITY_KIND + r"\b",
    re.I,
)
_EQUITY_EXCLUSION = re.compile(
    r"\b(?:not\s+inclu(?:ding|sive\s+of)|excluding)\b[^,;.()\n]*"
    r"|\b(?:excludes?|(?:does|do)\s+not\s+include|doesn['’]t\s+include|don['’]t\s+include)\b"
    r"(?:[^;.\n]|\.(?!\s|$))*"
    r"|\bin\s+addition\s+to\b[^\n]*"
    r"|\bpart\s+of\s+(?:(?:a|an|the|our|your)\s+)?total\s+(?:target\s+)?(?:cash\s+)?compensation\b[^\n]*",
    re.I,
)
_EQUITY_ADDON = re.compile(
    r"(?:,\s*|\s+)(?:\+|\bplus\b|\balong\s+with\b)\s+"
    r"(?:(?:a|an|our|the)\s+)?"
    r"(?:(?:comprehensive|competitive|full|generous|meaningful|attractive|additional)\s+)?"
    r"(?:(?P<benefit>benefits(?:\s+package)?|perks)|bonus(?:es)?|equity|stock|options|rsus?|shares)\b[^\n]*",
    re.I,
)
_EQUITY_CLAUSE_BREAK = re.compile(r"[;)\n]|\.(?=\s|$)")
_EQUITY_INCLUSION = re.compile(
    r"(?<!\bnot\s)(?<!n['’]t\s)(?<!\bnever\s)"
    r"\binclu(?:des?|ding|sive\s+of)\s+"
    r"(?:(?:a|an|the|our|your)\s+)?"
    r"(?:(?:\d+(?:\.\d+)?%\s+)?(?:annual|target|guaranteed|fixed)\s+|\d+(?:\.\d+)?%\s+)?"
    r"(?:base|salary|pay|cash|bonus(?:es)?|target|ote|incentive|commission)\b",
    re.I,
)
_EQUITY_INCLUSION_BREAK = re.compile(r"\bonly\b|[$€£¥]", re.I)


def _strip_equity_addon(m: re.Match[str]) -> str:
    if m.group("benefit"):
        return ""
    prefix = m.string[: m.start()]
    breaks = list(_EQUITY_CLAUSE_BREAK.finditer(prefix))
    clause = prefix[breaks[-1].end() :] if breaks else prefix
    inc = _EQUITY_INCLUSION.search(clause)
    if inc and not _EQUITY_INCLUSION_BREAK.search(clause[inc.end() :]):
        return m.group(0)
    return ""


def _states_equity_total(words: str) -> bool:
    cleaned = _EQUITY_EXCLUSION.sub("", words)
    cleaned = _EQUITY_ADDON.sub(_strip_equity_addon, cleaned)
    return bool(_EQUITY_TOTAL.search(cleaned))


# "TC" (total compensation) next to a figure: "£750k+ TC" (HIR-940, job 2979), "TC: £300k",
# "TC up to £300k", "£300k (TC)", "Up to £300k in TC", "£300k/year TC", "£300,000 per year TC"
# (HIR-1080). Case-sensitive `\bTC\b` so words like "TC39" or lowercase "tc" never match.
_TC_PERIOD = (
    r"(?:[ \t]*(?i:/|per|a|an|pro|im)[ \t]*(?i:year|yr|annum|jahr|jaar|month|mo|monat|maand"
    r"|hour|hr|h|stunde|uur)\b\.?"
    r"|[ \t]*(?i:annually|yearly|monthly|hourly|p\.?[ \t]?a\.?|p\.?[ \t]?m\.?)\b\.?)"
)
_TC_AFTER = re.compile(
    r"(?:" + _TC_PERIOD + r")?"
    r"[ \t]*(?:(?i:in|of|as)[ \t]+|,[ \t]*|\([ \t]*(?:(?i:in|of|as)[ \t]+)?)?TC\b"
)
_TC_BEFORE = re.compile(
    r"\bTC(?:[ \t]+(?i:range|package))?(?:[ \t]*[:\-–—](?:[ \t]*\n){0,2}|[ \t]+(?i:is|of))?"
    r"(?:(?:(?<=[:\-–—\n])[ \t]*|[ \t]+)(?i:up[ \t]+to|from|between|around|about|approx\.?"
    r"|approximately|starting[ \t]+at|over|above))?[ \t]*$"
)
_POINTS_BACK = re.compile(
    r"\b(?:this|these|that|the|above)\s+(?:range|ranges|figures?|amounts?|salary|pay)\b"
    r"|\b(?:listed|stated|shown)\s+above\b|^\s*(?:this|that|it)\s+(?:is|reflects)\b",
    re.I,
)
BASE_NAMED = re.compile(
    r"(?<!including )(?<!includes )(?<!include )\bbase\s+(?:salary|pay)\b", re.I
)

PERIOD_WORDS = (
    ("hour", re.compile(r"per\s+hour|an\s+hour|/\s?h(?:ou)?r\b|hourly|pro\s+stunde|stündlich|per\s+uur", re.I)),
    ("month", re.compile(r"per\s+month|a\s+month|/\s?mo(?:nth)?\b|monthly|pro\s+monat|monatlich|im\s+monat|per\s+maand|maandelijks|(?<![A-Za-z])p\.?\s?m\.?\b", re.I)),
    ("year", re.compile(r"per\s+year|a\s+year|/\s?y(?:ea)?r\b|per\s+annum|(?<![A-Za-z])p\.?\s?a\.?\b|annual|yearly|pro\s+jahr|jährlich|im\s+jahr|jahresgehalt|/\s?jahr\b|per\s+jaar|jaarlijks|bruto\s+jaar", re.I)),
)  # fmt: skip
# The words that belong to a figure (HIR-922): its clause, from the figures to the next comma,
# semicolon, bracket or full stop, and back from them to the clause's start ("Jahresgehalt:
# 65.000 €"). "€70,000 – €90,000, plus a monthly team event" has no period word of its own.
_CLAUSE_END = re.compile(r"[,;()\[\]]|\.(?=\s|$)")
# After the figures, a conjunction or "+" introducing an extra ("plus annual bonus", "and 30
# vacation days per year", "with an annual review") ends the figures' own period suffix so a
# time word in that tail cannot override an explicit label before the figures (HIR-1175).
_AFTER_CLAUSE_END = re.compile(
    r"[,;()\[\]]|\.(?=\s|$)|\+"
    r"|\b(?:plus|and|und|with|mit|without|ohne|sowie|zzgl\.?|zuzüglich|including|inkl\.?|excluding|exkl\.?)\b",
    re.I,
)

# --- places a pay sentence names (HIR-689 round 1) ----------------------------------------
# Pay stated for a named place that is not one of the job's ("the range across Switzerland"
# on a London job, "California Salary Range" on a Chicago job, "to be performed in Las Vegas
# NV" on a San Jose job) is that place's pay, not this job's. Each place has a parent
# (city -> state -> country -> EU); a named place fits the job when it is one of the job's
# places, a parent of one, or inside one (a Remote (EU) job fits "In Germany").
_PARENT = {
    # countries in the EU, and the EU itself
    **dict.fromkeys(
        ("Germany", "Netherlands", "France", "Spain", "Ireland", "Poland", "Portugal", "Italy",
         "Austria", "Sweden", "Denmark", "Finland", "Belgium", "Czechia", "Romania", "Greece",
         "Hungary", "Luxembourg", "Estonia", "Latvia", "Lithuania", "Bulgaria", "Croatia",
         "Slovakia", "Slovenia", "Cyprus", "Malta"),
        "EU",
    ),  # fmt: skip
    # US states
    **dict.fromkeys(
        ("California", "New York State", "Texas", "Massachusetts", "Washington", "Illinois",
         "Nevada", "Maryland", "New Jersey", "Colorado", "Virginia", "Georgia", "Florida",
         "Oregon", "Utah", "Arizona", "North Carolina", "Pennsylvania", "Ohio", "Michigan",
         "Minnesota", "Connecticut", "District of Columbia", "Tennessee", "Missouri",
         "Wisconsin", "Indiana", "Rhode Island", "Delaware", "Hawaii", "Alaska", "Idaho",
         "Montana", "Nebraska", "Kansas", "Oklahoma", "Iowa", "Kentucky", "Louisiana",
         "Alabama", "Mississippi", "Arkansas", "South Carolina", "New Hampshire", "Vermont",
         "Maine", "New Mexico", "North Dakota", "South Dakota", "West Virginia", "Wyoming"),
        "United States",
    ),  # fmt: skip
    # the job places (geo.CITIES) and the other cities pay lines name
    "Berlin": "Germany", "Hamburg": "Germany", "Frankfurt": "Germany", "Munich": "Germany",
    "Cologne": "Germany", "Stuttgart": "Germany", "Dusseldorf": "Germany", "Leipzig": "Germany",
    "Dresden": "Germany", "Hannover": "Germany", "Nuremberg": "Germany", "Bremen": "Germany",
    "Dortmund": "Germany", "Bonn": "Germany", "Karlsruhe": "Germany", "Mannheim": "Germany",
    "Aachen": "Germany", "Freiburg": "Germany", "Heidelberg": "Germany",
    "Amsterdam": "Netherlands", "Rotterdam": "Netherlands", "Utrecht": "Netherlands",
    "Eindhoven": "Netherlands", "The Hague": "Netherlands", "Delft": "Netherlands",
    "Groningen": "Netherlands", "Maastricht": "Netherlands",
    "London": "United Kingdom", "Manchester": "United Kingdom", "Edinburgh": "United Kingdom",
    "Bristol": "United Kingdom", "Birmingham": "United Kingdom", "Leeds": "United Kingdom",
    "Glasgow": "United Kingdom", "Belfast": "United Kingdom", "Cambridge": "United Kingdom",
    "Oxford": "United Kingdom", "Liverpool": "United Kingdom", "Sheffield": "United Kingdom",
    "Newcastle": "United Kingdom", "Cardiff": "United Kingdom", "Brighton": "United Kingdom",
    "Lisbon": "Portugal", "Porto": "Portugal",
    "Warsaw": "Poland", "Krakow": "Poland", "Wroclaw": "Poland", "Gdansk": "Poland",
    "Poznan": "Poland",
    "San Francisco": "California", "San Jose": "California", "Los Angeles": "California",
    "San Diego": "California", "New York": "New York State", "Jersey City": "New Jersey",
    "Austin": "Texas", "Dallas": "Texas", "Houston": "Texas", "Boston": "Massachusetts",
    "Seattle": "Washington", "Chicago": "Illinois", "Las Vegas": "Nevada",
    "Rockville": "Maryland", "Denver": "Colorado", "Atlanta": "Georgia", "Miami": "Florida",
    "Portland": "Oregon", "Philadelphia": "Pennsylvania", "Pittsburgh": "Pennsylvania",
    "Washington, D.C.": "District of Columbia",
    "Madrid": "Spain", "Barcelona": "Spain", "Valencia": "Spain", "Seville": "Spain",
    "Malaga": "Spain", "Bilbao": "Spain",
    "Paris": "France", "Lyon": "France", "Toulouse": "France", "Marseille": "France",
    "Bordeaux": "France", "Nantes": "France", "Lille": "France", "Strasbourg": "France",
    "Milan": "Italy", "Rome": "Italy", "Turin": "Italy", "Bologna": "Italy",
    "Florence": "Italy", "Naples": "Italy",
    "Dublin": "Ireland", "Vienna": "Austria", "Graz": "Austria",
    "Prague": "Czechia", "Brno": "Czechia", "Budapest": "Hungary",
    "Bucharest": "Romania", "Cluj": "Romania", "Sofia": "Bulgaria",
    "Brussels": "Belgium", "Antwerp": "Belgium", "Ghent": "Belgium",
    "Stockholm": "Sweden", "Gothenburg": "Sweden", "Malmo": "Sweden",
    "Copenhagen": "Denmark", "Helsinki": "Finland", "Tallinn": "Estonia",
    "Riga": "Latvia", "Vilnius": "Lithuania", "Athens": "Greece",
    "Bratislava": "Slovakia", "Ljubljana": "Slovenia", "Zagreb": "Croatia",
    "Zurich": "Switzerland", "Geneva": "Switzerland", "Basel": "Switzerland",
    "Bern": "Switzerland", "Lausanne": "Switzerland",
    "Oslo": "Norway",
    "Toronto": "Canada", "Vancouver": "Canada", "Montreal": "Canada",
    "Ottawa": "Canada", "Calgary": "Canada",
    "Sydney": "Australia", "Melbourne": "Australia",
    "Bangalore": "India", "Hyderabad": "India", "Mumbai": "India", "Pune": "India",
    "Tel Aviv": "Israel", "Tokyo": "Japan",
    "Remote (EU)": "EU",
}  # fmt: skip
_STATE_CODES = {
    "CA": "California", "NY": "New York State", "TX": "Texas", "MA": "Massachusetts",
    "WA": "Washington", "IL": "Illinois", "NV": "Nevada", "MD": "Maryland", "NJ": "New Jersey",
    "CO": "Colorado", "VA": "Virginia", "GA": "Georgia", "FL": "Florida", "OR": "Oregon",
    "UT": "Utah", "AZ": "Arizona", "NC": "North Carolina", "PA": "Pennsylvania", "OH": "Ohio",
    "MI": "Michigan", "MN": "Minnesota", "CT": "Connecticut", "DC": "District of Columbia",
}  # fmt: skip
# Other spellings of a place, beyond its own name (case-insensitive unless (?-i:...)).
_ALIASES = {
    "United States": r"United States|(?-i:U\.S\.A?\.?|USA|US)(?![A-Za-z$])",
    "United Kingdom": r"United Kingdom|Great Britain|Britain|England|Scotland|Wales|(?-i:UK|U\.K\.)(?![A-Za-z])",
    "Germany": r"Germany|Deutschland",
    "Netherlands": r"Netherlands|Nederland|Holland",
    "Switzerland": r"Switzerland|Schweiz|Suisse",
    "Austria": r"Austria|Österreich",
    "Czechia": r"Czechia|Czech Republic",
    "EU": r"Europe(?:an(?:\s+Union)?)?|Europa|Europäische[n]?\s+Union|(?-i:EU|EEA|EMEA)(?![A-Za-z])",
    "Munich": r"Munich|München|Muenchen",
    "Cologne": r"Cologne|Köln|Koeln",
    "Dusseldorf": r"D[uü]sseldorf|Duesseldorf",
    "Hannover": r"Hannover|Hanover",
    "Nuremberg": r"Nuremberg|Nürnberg|Nuernberg",
    "The Hague": r"The Hague|Den Haag",
    "Lisbon": r"Lisbon|Lisboa",
    "Warsaw": r"Warsaw|Warszawa",
    "Krakow": r"Krak[oó]w|Cracow",
    "Wroclaw": r"Wroc[lł]aw",
    "Gdansk": r"Gda[nń]sk",
    "Poznan": r"Pozna[nń]",
    "Malaga": r"M[aá]laga",
    "Seville": r"Seville|Sevilla",
    "Milan": r"Milan|Milano",
    "Rome": r"Rome|Roma",
    "Turin": r"Turin|Torino",
    "Vienna": r"Vienna|Wien",
    "Prague": r"Prague|Praha",
    "Cluj": r"Cluj(?:-Napoca)?",
    "Brussels": r"Brussels|Bruxelles|Brussel",
    "Antwerp": r"Antwerp|Antwerpen",
    "Gothenburg": r"Gothenburg|G[oö]teborg",
    "Malmo": r"Malm[oö]",
    "Copenhagen": r"Copenhagen|K[oø]benhavn",
    "Zurich": r"Zurich|Zürich",
    "Geneva": r"Geneva|Gen[eè]ve|Genf",
    "Montreal": r"Montr[eé]al",
    "Bangalore": r"Bangalore|Bengaluru",
    "New York": r"New York City|NYC|Manhattan|Brooklyn",
    "New York State": r"New York",
    "San Francisco": r"San Francisco|Bay Area",
    "San Jose": r"San Jose|Santa Clara|Sunnyvale|Mountain View|Palo Alto|Cupertino",
    "Washington, D.C.": r"Washington,?\s+D\.?\s?C\.?",
    # the state, not the capital ("Washington, D.C." is not Seattle's state)
    "Washington": r"Washington(?!,?\s+D\.?\s?C\b)",
}  # fmt: skip
_OTHER_COUNTRIES = ("Canada", "India", "Israel", "Australia", "Singapore", "Japan", "Mexico",
                    "Brazil", "Norway", "Switzerland", "United Kingdom", "United States")  # fmt: skip
_PLACE_NAMES = sorted({*_PARENT, *_PARENT.values(), *_OTHER_COUNTRIES} - {"Remote (EU)"})
_PLACE_RE = [
    (name, re.compile(r"(?<![A-Za-z])(?:" + _ALIASES.get(name, re.escape(name)) + r")(?![a-z])", re.I))
    for name in _PLACE_NAMES
]  # fmt: skip
_STATE_CODE_RE = re.compile(r"(?:,\s*|-)(" + "|".join(_STATE_CODES) + r")(?![A-Za-z$])")

# Unknown cities/places named in a pay sentence (HIR-925): even a city not on _PARENT
# ("Salary for our Coimbra hub", "Salary (Brno office)", "Salary in Sheffield", "based in
# Poznan or Katowice", "Salary (Coimbra)", "Salary in Łódź") is recognised as a place so its
# pay does not silently count as "no place named" and fit every job. Latin Extended-A/B and
# Latin Extended Additional letters are included so Polish, Czech, Slovak, Baltic, Romanian
# and other European city names match.
_LATIN_UPPER = "".join(
    chr(c) for r in (range(0x0041, 0x0250), range(0x1E00, 0x1F00)) for c in r if chr(c).isupper()
)
_LATIN_LOWER = "".join(
    chr(c) for r in (range(0x0041, 0x0250), range(0x1E00, 0x1F00)) for c in r if chr(c).islower()
)
_LATIN_ALPHA = _LATIN_UPPER + _LATIN_LOWER
_PLACE_WORD = rf"[{_LATIN_UPPER}][{_LATIN_LOWER}]+(?:[-'][{_LATIN_ALPHA}][{_LATIN_LOWER}]+)*"
_CAND_PLACE = rf"(?:St\.?\s+)?{_PLACE_WORD}(?:\s+{_PLACE_WORD})?"
_PLACE_COORD = r"\s*(?:/|\b(?:or|and|&|oder|und)\b)\s*"
_LOC_NOUN_AFTER = re.compile(
    rf"(?<![{_LATIN_ALPHA}])(?P<list>{_CAND_PLACE}(?:{_PLACE_COORD}{_CAND_PLACE})*)"
    r"\s+(?i:offices?|hubs?|locations?|sites?|branch(?:es)?|campus(?:es)?|hq|headquarters"
    r"|b(?:ü|ue)ros?|standorte?|niederlassung(?:en)?|kantoor|vestiging)\b"
)
_LOC_NOUN_BEFORE = re.compile(
    r"\b(?i:standort|b(?:ü|ue)ro|office|hub|location|site|branch|campus|kantoor|vestiging)"
    rf"\s+(?:(?i:in|at)\s+)?(?P<list>{_CAND_PLACE}(?:{_PLACE_COORD}{_CAND_PLACE})*)(?!['’]s\b)"
)
_STRONG_PREP_PLACE = re.compile(
    r"\b(?i:(?:based|located|performed|working|living|residing|hired|employed|situated)\s+in)"
    rf"\s+(?P<list>{_CAND_PLACE}(?:{_PLACE_COORD}{_CAND_PLACE})*)(?!['’]s\b)"
)
_BARE_IN_PLACE = re.compile(
    rf"\b(?i:in)\s+(?P<list>{_CAND_PLACE}(?:{_PLACE_COORD}{_CAND_PLACE})*)(?!['’]s\b)"
)
_ACROSS_WITHIN_PLACE = re.compile(
    rf"\b(?i:across|within)\s+(?P<list>{_CAND_PLACE}(?:{_PLACE_COORD}{_CAND_PLACE})*)(?!['’]s\b)"
)
_NON_LOC_IN_HEAD = re.compile(
    r"\b(?:teams?|experience|background|focus(?:ing|ed)?|expertise|domain|invest(?:ed|ing)?"
    r"|leaders?|leading|specialis(?:t|ts|ing|ed)|specializ(?:ing|ed)|skills?|career"
    r"|interest(?:ed)?|passion|degree|masters?|bachelors?|phd|fluent|proficient|strong|proven"
    r"|pioneering|innovating)\s*$",
    re.I,
)
_LOC_ACROSS_HEAD = re.compile(
    r"(?:^|[,;:(\-–—]|\b(?:salary|salaries|pay|compensation|range|band|role|position|job"
    r"|candidates?|employees?|filled|based|located|performed|gehalt|verg(?:ü|ue)tung|salaris))\s*$",
    re.I,
)
_PAREN_PLACE = re.compile(
    r"\b(?i:salary|salaries|pay|compensation|gehalt|verg(?:ü|ue)tung|salaris|range|band)"
    rf"\s*\(\s*(?P<list>{_CAND_PLACE}(?:{_PLACE_COORD}{_CAND_PLACE})*)\s*\)"
)
_PAREN_AT_END = re.compile(
    rf"\(\s*(?P<list>{_CAND_PLACE}(?:{_PLACE_COORD}{_CAND_PLACE})*)\s*\)\s*[.!?:;]*$"
)
_REMOTE_LINE = re.compile(r"\bremote(?:ly)?\b", re.I)
# Words that appear capitalised in these frames without naming a city or region (office types,
# departments, months, languages, currencies, pay terms, German nouns after "in").
_NON_PLACE_WORDS = frozenset(
    {
        "home",
        "head",
        "main",
        "central",
        "modern",
        "new",
        "hybrid",
        "remote",
        "local",
        "regional",
        "global",
        "international",
        "national",
        "corporate",
        "company",
        "primary",
        "shared",
        "open",
        "flexible",
        "virtual",
        "digital",
        "physical",
        "onsite",
        "on-site",
        "our",
        "the",
        "this",
        "that",
        "your",
        "their",
        "its",
        "any",
        "each",
        "every",
        "all",
        "other",
        "another",
        "multiple",
        "various",
        "select",
        "selected",
        "major",
        "key",
        "core",
        "work",
        "job",
        "role",
        "position",
        "team",
        "staff",
        "office",
        "offices",
        "hub",
        "hubs",
        "site",
        "sites",
        "branch",
        "branches",
        "campus",
        "location",
        "locations",
        "area",
        "tech",
        "technology",
        "data",
        "engineering",
        "engineer",
        "product",
        "research",
        "innovation",
        "software",
        "design",
        "delivery",
        "cloud",
        "science",
        "finance",
        "healthcare",
        "production",
        "sales",
        "marketing",
        "operations",
        "security",
        "consulting",
        "banking",
        "insurance",
        "retail",
        "automotive",
        "telecom",
        "energy",
        "media",
        "gaming",
        "robotics",
        "defence",
        "defense",
        "aerospace",
        "analytics",
        "platform",
        "infrastructure",
        "machine",
        "learning",
        "deep",
        "artificial",
        "intelligence",
        "computer",
        "vision",
        "natural",
        "language",
        "processing",
        "generative",
        "backend",
        "frontend",
        "fullstack",
        "development",
        "computing",
        "business",
        "quantitative",
        "embedded",
        "distributed",
        "systems",
        "applied",
        "fintech",
        "medtech",
        "edtech",
        "healthtech",
        "biotech",
        "deeptech",
        "salary",
        "salaries",
        "pay",
        "compensation",
        "wage",
        "wages",
        "base",
        "gross",
        "brutto",
        "net",
        "netto",
        "annual",
        "yearly",
        "monthly",
        "hourly",
        "full-time",
        "part-time",
        "full",
        "part",
        "estimated",
        "approximate",
        "minimum",
        "maximum",
        "negotiable",
        "competitive",
        "commensurate",
        "depending",
        "experience",
        "senior",
        "junior",
        "mid",
        "lead",
        "principal",
        "intern",
        "trainee",
        "contractor",
        "permanent",
        "fixed",
        "bonus",
        "equity",
        "stock",
        "benefits",
        "package",
        "total",
        "cash",
        "target",
        "range",
        "band",
        "level",
        "grade",
        "tier",
        "starting",
        "expected",
        "typical",
        "average",
        "actual",
        "current",
        "euro",
        "euros",
        "dollar",
        "dollars",
        "pound",
        "pounds",
        "sterling",
        "franc",
        "francs",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "spring",
        "summer",
        "fall",
        "autumn",
        "winter",
        "english",
        "german",
        "dutch",
        "french",
        "spanish",
        "italian",
        "portuguese",
        "polish",
        "python",
        "java",
        "rust",
        "typescript",
        "javascript",
        "linux",
        "kubernetes",
        "docker",
        "react",
        "ruby",
        "scala",
        "kotlin",
        "swift",
        "golang",
        "addition",
        "kind",
        "line",
        "advance",
        "person",
        "house",
        "general",
        "practice",
        "compliance",
        "accordance",
        "mind",
        "charge",
        "touch",
        "place",
        "time",
        "terms",
        "case",
        "fact",
        "order",
        "return",
        "exchange",
        "support",
        "collaboration",
        "partnership",
        "series",
        "vollzeit",
        "teilzeit",
        "höhe",
        "hoehe",
        "anlehnung",
        "festanstellung",
        "kooperation",
        "zusammenarbeit",
        "absprache",
        "verbindung",
        "kombination",
        "form",
        "bezug",
        "prozent",
        "aktien",
        "raten",
        "präsenz",
        "praesenz",
        "zukunft",
        "echtzeit",
        "produktion",
        "entwicklung",
        "forschung",
        "beratung",
        "bar",
        "entgeltgruppe",
        "tarifgruppe",
        "gehaltsstufe",
        "gehaltsstufen",
        "monatsgehältern",
        "monatsgehaeltern",
        "unbefristet",
        "befristet",
        "gehalt",
        "vergütung",
        "verguetung",
        "salaris",
        "jahr",
        "monat",
        "stunde",
        "abhängigkeit",
        "abhaengigkeit",
        "erfahrung",
        "qualifikation",
        "qualifikationen",
        "vereinbarung",
        "verhandlungsbasis",
        "verhandlungssache",
        "verhandelbar",
        "abstimmung",
        "richtwert",
        "per",
        "annum",
        "bruto",
        "fulltime",
        "parttime",
        "exempt",
        "non-exempt",
        "salaried",
        "indicative",
        "jaar",
        "maand",
        "uur",
        "marktconform",
        "onderhandelbaar",
        "pro",
        "rata",
        "annually",
        "annualized",
        "annualised",
        "prorated",
        "biweekly",
        "quarterly",
        "weekly",
        "daily",
        "payments",
        "logistics",
        "supply",
        "chain",
        "commerce",
        "ecommerce",
        "e-commerce",
        "marketplace",
        "checkout",
        "billing",
        "growth",
        "trust",
        "safety",
        "search",
        "ads",
        "advertising",
        "messaging",
        "streaming",
        "voice",
        "video",
        "audio",
        "speech",
        "fraud",
        "risk",
        "credit",
        "trading",
        "wealth",
        "crypto",
        "blockchain",
        "climate",
        "mobility",
        "travel",
        "hospitality",
        "education",
        "health",
        "wellness",
        "legal",
        "privacy",
        "governance",
        "identity",
        "access",
        "observability",
        "monitoring",
        "storage",
        "compute",
        "networking",
        "database",
        "databases",
        "year",
        "month",
        "hour",
        "week",
        "day",
        "for",
        "with",
        "from",
        "and",
        "the",
        "is",
        "are",
    }
)
_CAMEL_CASE = re.compile(rf"[{_LATIN_LOWER}][{_LATIN_UPPER}]")
_PAY_OR_LEVEL_WORD = re.compile(
    r"(?:gehalt|brutto|bruto|netto|lohn|verg(?:ü|ue)tung|salaris|verhandlungs(?:basis|sache)"
    r"|-level|level|annually|annuali[sz]ed|monthly|hourly|weekly|biweekly|quarterly|prorated)$",
    re.I,
)


def _clean_place_candidate(raw: str) -> str | None:
    """Return a canonical unknown-place key if `raw` looks like a city or region name not
    already in _PLACE_RE, else None."""
    words = raw.split()
    while words and words[-1].lower() in _NON_PLACE_WORDS:
        words.pop()
    if not words or (
        words[0].lower() in _NON_PLACE_WORDS and not (len(words) >= 2 and words[0].lower() == "new")
    ):
        return None
    if any(_CAMEL_CASE.search(w) or _PAY_OR_LEVEL_WORD.search(w) for w in words):
        return None
    cand = " ".join(words)
    if len(cand) < 3 or any(rx.search(cand) for _, rx in _PLACE_RE) or _STATE_CODE_RE.search(cand):
        return None
    if cand.lower() in _NON_PLACE_WORDS or all(w.lower() in _NON_PLACE_WORDS for w in words):
        return None
    return f"unknown:{cand.lower()}"


def _unknown_places(sentence: str) -> set[str]:
    out = set()
    for rx in (
        _LOC_NOUN_AFTER,
        _LOC_NOUN_BEFORE,
        _STRONG_PREP_PLACE,
        _PAREN_PLACE,
        _PAREN_AT_END,
    ):
        for m in rx.finditer(sentence):
            for part in re.split(_PLACE_COORD, m.group("list")):
                if key := _clean_place_candidate(part.strip()):
                    out.add(key)
    for m in _BARE_IN_PLACE.finditer(sentence):
        if _NON_LOC_IN_HEAD.search(sentence[: m.start()]):
            continue
        for part in re.split(_PLACE_COORD, m.group("list")):
            if key := _clean_place_candidate(part.strip()):
                out.add(key)
    for m in _ACROSS_WITHIN_PLACE.finditer(sentence):
        if not _LOC_ACROSS_HEAD.search(sentence[: m.start()]):
            continue
        for part in re.split(_PLACE_COORD, m.group("list")):
            if key := _clean_place_candidate(part.strip()):
                out.add(key)
    return out


def _lineage(place: str) -> set[str]:
    out = set()
    while place and place not in out:
        out.add(place)
        place = _PARENT.get(place)
    return out


def named_places(sentence: str) -> set[str]:
    """The places a sentence names, by the known-place list above plus unknown city phrases
    (_unknown_places, HIR-925)."""
    found = {name for name, rx in _PLACE_RE if rx.search(sentence)}
    found |= {_STATE_CODES[m.group(1)] for m in _STATE_CODE_RE.finditer(sentence)}
    found |= _unknown_places(sentence)
    return found


def _fits(named: set[str], places) -> bool:
    """True when the sentence names no place, or one that fits one of the job's places."""
    if not named:
        return True
    for place in places or ():
        place = "EU" if place == "Remote (EU)" else place
        up = _lineage(place)
        for n in named:
            if n in up or place in _lineage(n):
                return True
    return False


# A labelled pay/location zone ("Zone 1 Pay Range", "Zone A:", "Zone II", "US Zone 1",
# HIR-827). Excludes "time zone" and requires a digit or uppercase letter / Roman numeral
# so prose like "in this time zone a salary of $150,000" never matches.
_PAY_ZONE = re.compile(
    r"(?<!\b(?i:time)\s)(?<!\b(?i:time)-)\b(?i:zone)"
    r"(?:\s*-?\s*\d{1,2}[A-Za-z]?|(?:\s+|-\s*)(?:I{1,3}|IV|V|[A-Z]))\b"
)


def _unnamed_zone(sentence: str, places) -> bool:
    """True when `sentence` labels pay with a zone ("Zone 1 Pay Range", "Zone A:", HIR-827)
    without naming sub-country places (cities or US states) that cover every one of the job's
    places. Naming only a country ("US Zone 1") does not say which cities are in that zone."""
    if not _PAY_ZONE.search(sentence):
        return False
    if not places:
        return True
    specific = {
        p for p in _narrowest(named_places(sentence)) if p in _PARENT and _PARENT[p] != "EU"
    }
    return not specific or not _covers_all(specific, places)


# The money each of the job's places pays in (HIR-689 follow-up, job 1593). Pay in a
# currency none of the job's places uses ("250,000 to 300,000 USD per year (or local
# equivalent)" on a London job) is a band for somewhere else, or one to be converted: it is
# not this job's stated pay.
_HOME_CURRENCY = {
    "United States": "USD",
    "United Kingdom": "GBP",
    "Switzerland": "CHF",
    "EU": "EUR",
}


def _currency_fits(currency: str, places) -> bool:
    """True when the job has no places, one of them pays in `currency`, or one of them is a
    place whose money this module does not know."""
    if not places:
        return True
    for place in places:
        up = _lineage("EU" if place == "Remote (EU)" else place)
        home = {_HOME_CURRENCY[x] for x in up if x in _HOME_CURRENCY}
        if not home or currency in home:
            return True
    return False


YEAR_FROM = 20_000
# No yearly salary in these currencies is below this: "Base salary range: USD 121, per year" is
# a figure the job board cut off (job 4209, HIR-822).
YEAR_MIN = 10_000
MONTH_RANGE = (1_000, 9_999)
# No salary paid by the month or the hour is below these, in these currencies (HIR-924): "On-call
# pay: €500 per month" and "Shift differential pay of $3 per hour" are extras, not a salary. An
# intern or trainee may be paid less by the month ("Een stagevergoeding van € 350 per maand",
# job 2206), so a posting for one keeps its small monthly pay.
MONTH_MIN = 1_000
HOUR_MIN = 5
_TRAINEE = re.compile(
    r"\bintern(?:s|ship|ships)?\b|\btrainees?\b|praktik|werkstudent|working\s+student"
    r"|stagiair|stagevergoeding|\bstage(?:plaats|periode)\b|apprentice|\bausbildung|\bazubi"
    r"|stipend",
    re.I,
)


@dataclass(frozen=True)
class Pay:
    min: int | None
    max: int
    currency: str
    period: str
    quote: str


def too_small_for_a_year(lo: int | None, hi: int | None, period: str | None) -> bool:
    """True when a salary said to be yearly has an end too small to be one (YEAR_MIN). Pay
    per month or per hour is never judged here: an internship at €350 a month is real
    (job 2206)."""
    return period == "year" and any(x is not None and x < YEAR_MIN for x in (lo, hi))


def too_small_for_a_salary(
    lo: int | None, hi: int | None, period: str | None, text: str = ""
) -> bool:
    """True when pay said to be per month or per hour has an end too small to be a salary
    (MONTH_MIN, HOUR_MIN), HIR-924. Small monthly pay in a posting for an intern or trainee
    (_TRAINEE) is real, so it is never judged too small."""
    ends = [x for x in (lo, hi) if x is not None]
    if period == "hour":
        return any(x < HOUR_MIN for x in ends)
    if period == "month":
        return any(x < MONTH_MIN for x in ends) and not _TRAINEE.search(text)
    return False


def too_big_for_period(lo: int | None, hi: int | None, period: str | None) -> bool:
    """True when pay said to be per month or per hour is a yearly-sized figure (YEAR_FROM or
    more): "€70,000 – €90,000 a month" is a year's salary read with the wrong period, which
    would show the job 12 or 2,000 times too well paid (HIR-922)."""
    return period in ("month", "hour") and any(x is not None and x >= YEAR_FROM for x in (lo, hi))


def _number(raw: str, k: bool) -> int | None:
    """'64.000' 64000, '43,000.00' 43000, '4.500,00' 4500, '4500' 4500, '90' + k 90000."""
    s = raw
    m = re.fullmatch(r"(\d{1,3})((?:([.,])\d{3})(?:\3\d{3})*)(?:([.,])(\d{1,2}))?", s)
    if m and not (m.group(4) and m.group(4) == m.group(3)):
        whole = int(m.group(1) + re.sub(r"[.,]", "", m.group(2)))
        frac = m.group(5)
        if k:
            return None  # "64.000k" is not a way pay is written
        return whole + (1 if frac and int(frac.ljust(2, "0")) >= 50 else 0)
    m = re.fullmatch(r"(\d+)(?:[.,](\d{1,2}))?", s)
    if not m:
        return None
    if k:
        value = float(m.group(1) + "." + (m.group(2) or "0")) * 1000
        return int(round(value))
    frac = m.group(2)
    return int(m.group(1)) + (1 if frac and int(frac.ljust(2, "0")) >= 50 else 0)


def _currency(pre: str | None, post: str | None) -> str | None | bool:
    """The stored code, None for no sign at all, False for money we do not store (or two
    different signs on one amount)."""
    codes = set()
    for c in (pre, post):
        if not c:
            continue
        if c.lower() in ("euro", "euros"):
            c = "EUR"  # "120,000 - 130,000 euro" (HIR-722, job 1824)
        if c in CURRENCY:
            codes.add(CURRENCY[c])
        else:
            return False  # CA$, A$, CAD, ...
    if len(codes) > 1:
        return False
    return codes.pop() if codes else None


@dataclass
class _Amount:
    start: int
    end: int
    value: int | None
    currency: str | None | bool
    plus: bool
    k: bool


# A web address: a "$" or a number in it is part of the link, not money ("click here
# (https://wd5.myworkday.com/ryder/d/task/2998$46522.htmld)", job 4074, HIR-781).
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)


def _amounts(sentence: str) -> list[_Amount]:
    out = []
    links = [m.span() for m in _URL.finditer(sentence)]
    for m in _AMOUNT.finditer(sentence):
        if any(s <= m.start() < e for s, e in links):
            continue
        k = bool(m.group("k"))
        out.append(
            _Amount(
                m.start(),
                m.end(),
                _number(m.group("num"), k),
                _currency(m.group("pre"), m.group("post")),
                bool(m.group("plus") or m.group("post_plus")),
                k,
            )
        )
    return out


# A sentence ends at ". " before a capital (unless the full stop is an abbreviation's,
# _ABBREVIATION), a line break or a bullet. Sentences the feed
# glued together ("100% of the timeRequired Education") stay one sentence for every check:
# splitting at a capital inside a word also splits "DevOps", "PyTorch" or "JavaScript",
# and could cut a place or a "total compensation" off the figures it qualifies (HIR-689
# round 2). The glue is used only to shorten the quote (_GLUE, _quote).
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+(?=[A-ZÀ-Þ*\"'])|\n+|\s+•\s+")
# A full stop that belongs to an abbreviation ends no sentence, even before a capital:
# "80.000 - 100.000 € inkl. Bonus" and "$150,000 - $200,000 p.a. California only" are one
# sentence each, so "Bonus" and "California" stay with the figures they qualify (HIR-689
# round 3). When the abbreviation really did end the sentence, the next one is read with
# it: that can only add words to check, so it can only turn a reading into None.
_ABBREVIATION = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(?:inkl|incl|zzgl|exkl|excl|ca|approx|bzw|ggf|etc|max|min|z\.\s?b"
    r"|p\.\s?a|p\.\s?m|e\.\s?g|i\.\s?e)\.$",
    re.I,
)
# Where two sentences were glued: a whole lower-case word (two letters or more, nothing
# before it but a space or a sign) or a full stop, straight before a capitalised word.
# "timeRequired" is glue; "DevOps", "PyTorch", "GitHub", "iPhone" are words.
_GLUE = re.compile(r"(?:(?<![A-Za-z])[a-z]{2,}|[.!?])(?=[A-Z][a-z]{2})")


def _sentences(text: str):
    """(start, end) of each sentence or line of the text."""
    start = 0
    for m in _SENTENCE_END.finditer(text):
        if (
            m.group().isspace()
            and "\n" not in m.group()
            and _ABBREVIATION.search(text, start, m.start())
        ):
            continue  # "inkl. Bonus": the full stop is the abbreviation's
        yield start, m.start()
        start = m.end()
    yield start, len(text)


def _period(
    sentence: str, lo: int | None, hi: int, start: int = 0, end: int | None = None
) -> str | None:
    """The period of the figures at sentence[start:end] (HIR-922). A period word in their own
    clause says it: the nearest one after the figures, else the nearest one before them. A
    period word elsewhere in the sentence counts for an hour only under 1,000 and for a month
    only under 20,000: "€70,000, plus a monthly team event" and "€70,000, and our office is
    an hour from Berlin" are yearly. A year word elsewhere still counts at any size, so
    "USD 121, per year" stays a year and is refused as too small. With no word, by size."""
    end = len(sentence) if end is None else end
    stop = _AFTER_CLAUSE_END.search(sentence, end)
    after = sentence[end : stop.start() if stop else len(sentence)]
    before = sentence[:start]
    cut = [m.end() for m in _CLAUSE_END.finditer(before)]
    before = before[cut[-1] :] if cut else before
    before_hits = [(m.end(), name) for name, words in PERIOD_WORDS for m in words.finditer(before)]
    # When `before` already carries an explicit period label ("Annual salary: £18,000 paid
    # monthly"), ignore a payout-cadence suffix starting at "paid" in `after` (HIR-1176).
    # Otherwise keep `after` intact so "paid annually" / "paid monthly" beats trailing perks.
    after_for_hits = after
    if before_hits and (paid := re.search(r"\bpaid\b", after, re.I)):
        after_for_hits = after[: paid.start()]
    hits = [
        (m.start(), name) for name, words in PERIOD_WORDS for m in words.finditer(after_for_hits)
    ]
    if hits:
        return min(hits)[1]
    if before_hits:
        return max(before_hits)[1]
    top = hi if hi is not None else lo
    fits = {
        "hour": top < MONTH_RANGE[0],
        "month": top < YEAR_FROM,
        "year": True,  # a figure too small for it is refused, not read by size (HIR-822)
    }
    for name, words in PERIOD_WORDS:
        if fits[name] and words.search(sentence):
            return name
    if hi >= YEAR_FROM:
        return "year"
    if MONTH_RANGE[0] <= (lo if lo is not None else hi) and hi <= MONTH_RANGE[1]:
        return "month"
    return None


_UNREADABLE = object()

# Extras listed after the pay figures, joined with "+" or "plus" and holding no figure of
# their own: "€80k - €120k base + meaningful equity" (HIR-746, job 3791). The figures are the
# base pay and the extras come on top of it, so the extras do not make the sentence money of
# another kind. Only equity, stock, options, bonus and benefits: a tail naming commission,
# OTE, variable or incentive pay, a total, or "including", or with a figure in it, stays in
# the sentence and gives None as before.
_ADD_ON_TAIL = re.compile(
    # the lead may hold a few words ("Bruttojahresgehalt, abhängig von deiner Erfahrung,",
    # job 297) and the extras end in a short code in brackets ("plus Equity (VSOP).", HIR-808;
    # other words in brackets stay, so "+ equity (full package)" is still a package)
    r"(?P<lead>[^\d$€£+]{0,60}?)\s*(?:\+|\bplus\b)\s*"
    r"(?P<extras>[A-Za-z][A-Za-z\s,&+\-]*?(?:\s*\((?-i:[A-Z]{2,6})\))?)\s*[.!)]?\s*",
    re.I,
)
_ADD_ON_EXTRA = re.compile(
    r"equity|stock|options|\besop\b|\bvsop\b|bonus|benefits|\brsus?\b|shares"
    # extra pay on top of base, named with no figure: "$25 per hour plus overtime pay" (HIR-924)
    r"|\bovertime\b|\bon[- ]call\b|\bshift\s+(?:differential|premium)",
    re.I,
)
_ADD_ON_BLOCK = re.compile(
    r"commission|\bote\b|on[- ]target|variable|incentive|total|includ|inkl|incl", re.I
)
# The same extras after ", with": "$250,800–$286,200, with performance-based incentives" (job
# 4091), ", with performance and profitability bonuses and a retirement plan funded by
# Capital" (job 3532), ", with bonus eligibility and comprehensive benefits" (job 3973,
# HIR-822). Only these words may stand in the tail, so "with commission", "with bonus
# included" or "with equity making up a third" is not one and gives None as before.
_WITH_TAIL = re.compile(
    r"(?P<lead>[^\d$€£+]{0,60}?),\s*with\s+"
    r"(?P<extras>(?:(?:an?|and|or|performance|profitability|based|annual|discretionary"
    r"|comprehensive|competitive|generous|additional|long|short|term|eligibility|potential"
    r"|bonus(?:es)?|incentives?|equity|stock|options|shares|rsus?|grants?|benefits"
    r"|retirement\s+plan(?:\s+funded\s+by\s+\w+)?)\b[\s,&/-]*)+)[.!)]?\s*",
    re.I,
)
_WITH_EXTRA = re.compile(_ADD_ON_EXTRA.pattern + r"|incentive", re.I)


def _without_add_on(sentence: str, money: list) -> str:
    """The sentence without the extras listed after its last pay figure, when they are only
    extras on top of base pay (_ADD_ON_TAIL, _WITH_TAIL); otherwise the sentence as it is."""
    last = max(a.end for a in money)
    # the top of a range may carry no sign of its own ("CHF 80,000 - 95,000, with bonus")
    # ... but only when that signed figure is not itself the top of a range: in "$120,000 -
    # $150,000 and 200,000 for senior staff" the 200,000 is another figure (HIR-895)
    found = _amounts(sentence)
    top = next((a for a in found if a.start >= last), None)
    signed = next(a for a in money if a.end == last)
    ends_range = any(
        b.end <= signed.start and _BETWEEN.fullmatch(sentence[b.end : signed.start]) for b in found
    )
    if top is not None and not ends_range and _BETWEEN.fullmatch(sentence[last : top.start]):
        last = top.end
    m = _WITH_TAIL.fullmatch(sentence, last)
    if m and _WITH_EXTRA.search(m.group("extras")) and not _ADD_ON_BLOCK.search(m.group("lead")):
        return sentence[: last + len(m.group("lead"))]
    m = _ADD_ON_TAIL.fullmatch(sentence, last)
    if (
        m
        and _ADD_ON_EXTRA.search(m.group("extras"))
        and not _ADD_ON_BLOCK.search(m.group("extras") + m.group("lead"))
    ):
        return sentence[: last + len(m.group("lead"))]
    return sentence


# Google's pay line (HIR-940): a place, one range, then a bonus as a percentage on top of it,
# "US: $183000 - $265000 (USD) + 20% bonus target + equity + benefits". The whole line must
# have this shape, so "including a 20% bonus", "OTE" or a bonus in money is not one. The "+"
# stands apart from the figure: one that touches it ("$265000+") is a floor.
_BASE_THEN_BONUS = re.compile(
    r"(?P<base>(?P<place>[^:\d$€£]{2,40}):\s*(?P<range>[^()%:]+?))"
    r"(?:\s*\((?P<code>EUR|USD|GBP|CHF)\))?"
    r"\s+\+\s*\d{1,3}(?:\.\d+)?\s?%\s+bonus\s+target"
    r"(?:\s*\+\s*(?:equity|stock|benefits))*\s*\.?"
)


def _base_before_bonus(sentence: str, places) -> str | None:
    """The part of a _BASE_THEN_BONUS line that states base pay ("US: $183000 - $265000"),
    or None when the line has another shape, names no known place or one that does not fit
    every place of the job, or gives the currency twice, differently."""
    m = _BASE_THEN_BONUS.fullmatch(sentence)
    if not m:
        return None
    place = m.group("place").strip()
    named = {name for name, rx in _PLACE_RE if rx.fullmatch(place)}
    if not named or not all(_fits(named, [p]) for p in places or ()):
        return None
    figures = _figures_only(m.group("range"))
    if figures is None or len(figures) != 2:
        return None
    signs = {a.currency for a in figures if a.currency is not None}
    if m.group("code") and signs != {CURRENCY[m.group("code")]}:
        return None
    return m.group("base")


# Leading list bullets before a figures-only line ("- €60.000 - €80.000", "• $153K – $210.5K",
# "- • €45K – €58K", HIR-896). ASCII dashes/asterisks require space after them so a negative sign
# touching a figure is never treated as a bullet.
_BULLET = r"(?:[-*–—]\s+|[•▪▸◦·]\s*)"
_LEADING_BULLET = re.compile(r"^\s*(?:" + _BULLET + r")+")


def _figures_only(line: str) -> list | None:
    """The amounts of a line that holds nothing but one figure or one range, with at least
    one currency sign, maybe with a list bullet, maybe in brackets, maybe with a period word
    after it ("$95,770.00 - $133,630.00", "- €60.000 - €80.000", "• $153K – $210.5K",
    "(€60K – €130K)", "€70,000 - €90,000 per year"); otherwise None."""
    line = _LEADING_BULLET.sub("", line)
    found = _amounts(line)
    if not 1 <= len(found) <= 2 or all(a.currency is None for a in found):
        return None
    if not re.fullmatch(r"[\s(\[]*", line[: found[0].start]):
        return None
    # extras on top of base pay may follow the figures ("€85,000 to €160,000 annually, plus
    # equity.", job 1688, HIR-808); the label and NOT_PAY still judge the rest
    tail = _without_add_on(line, found)[found[-1].end :]
    for _, words in PERIOD_WORDS:  # the whole word: "annually", not "annual" + "ly"
        tail = re.sub(f"(?:{words.pattern})\\w*", "", tail, count=1, flags=re.I)
    if not re.fullmatch(r"[\s)\].,]*", tail):
        return None
    if len(found) == 2 and not _BETWEEN.fullmatch(line[found[0].end : found[1].start]):
        return None
    return found


# A label on its own line: no money in it, short, and a line of its own in the posting.
_LABEL_MAX = 80
_MIN_LABEL = re.compile(r"(?:minimum|min\.?)\s+(?P<rest>[^\d$€£]+?)\s*:?", re.I)
_MAX_LABEL = re.compile(r"(?:maximum|max\.?)\s+(?P<rest>[^\d$€£]+?)\s*:?", re.I)
# A heading (a job title): no sentence punctuation at its end.
_HEADING = re.compile(r"[^.:;!?,]*[A-Za-zÀ-ÿ][^.:;!?,]*")
# Dedicated heading/sub-label/prose allowlists for multi-line salary headings (HIR-896).
# Stricter than PAY_WORDS so headings like "About Coinbase", "Our Customer Base", "Database",
# or "Paid Time Off" never trigger, and arbitrary sub-labels ("Home office:", "Total:",
# "Zone 1:") or non-range prose ("We provide €2,000 for home office equipment.") are not joined.
_PAY_HEADING = re.compile(
    r"\b(?:base\s+(?:salary|pay|compensation)|salary|salaries|compensation"
    r"|pay(?:\s+(?:range|band|bracket|scale))?(?=\s*[:\-–—]?$)"
    r"|gehalt|jahresgehalt|bruttogehalt|grundgehalt|verg(?:ü|ue)tung|entgelt"
    r"|lohn|salaris|loon|remuneration|renumeration)\b"
    r"|💶|💵|💷|💰",
    re.I,
)
_PAY_SUBLABEL = re.compile(
    r"(?:(?:annual|yearly|monthly|hourly|gross|brutto|base|expected|typical|target|starting)\s+)*"
    r"(?:range|band|bracket|scale|spanne|gehaltsspanne"
    r"|annual|yearly|monthly|hourly|gross|brutto"
    r"|minimum|min\.?|maximum|max\.?|from|starting\s+at|at\s+least|up\s+to|ab|mindestens|bis\s+zu)"
    r"\s*:?",
    re.I,
)
_PAY_PROSE = re.compile(
    r"^(?:" + _BULLET + r")?"
    r"(?:(?:the|our|this|expected|target|typical|annual|yearly|monthly|gross|brutto|base)\s+)*"
    r"(?:range|band|bracket|spanne)"
    r"(?:\s+(?:for\s+(?:this|the)\s+(?:role|position|job)|is|starts?\s+at|runs|lies|liegt\s+bei|betr(?:ä|ae)gt)|\s*:)",
    re.I,
)


def _units(text: str):
    """What read_pay reads, in posting order: (words read, words quoted, pay named). Each is
    one sentence of the posting (_sentences), except:
    - a line holding only figures (optionally bulleted), read with its label on the line above
      it (HIR-781, HIR-896): "Salary Range:\\n$95,770.00 - $133,630.00" (job 4010); "Salary:\\n
      - €60.000 - €80.000"; "Compensation\\n• $153K – $210.5K" (job 1069); "Minimum Pay Range\\n
      $140,000.00\\nMaximum Pay Range\\n$150,000.00", one range (job 4074); and "AI FULL STACK
      ENGINEER\\n(€60K – €130K)", a range in brackets alone under a heading (job 71).
    - a pay heading (_PAY_HEADING) followed by an allowlisted sub-label (_PAY_SUBLABEL, e.g.
      "Range:", "Annual:", "Up to:") and a figures-only line
      ("Salary\\nRange:\\n€60.000 - €80.000 per year", HIR-896).
    - a pay heading (_PAY_HEADING) followed directly by a range/band sentence (_PAY_PROSE)
      that states money with no pay word of its own
      ("Base salary\\nThe range is €60.000 - €80.000 per year", HIR-896).
    The words quoted are always a piece of the posting."""
    spans = [(s, e) for s, e in _sentences(text) if text[s:e].strip()]

    def line(i):
        return text[spans[i][0] : spans[i][1]].strip()

    def own_line(i):  # starts a line, and the next unit starts the next line
        before = i == 0 or "\n" in text[spans[i - 1][1] : spans[i][0]]
        return before and i + 1 < len(spans) and "\n" in text[spans[i][1] : spans[i + 1][0]]

    def label(i):
        return (
            own_line(i)
            and len(line(i)) <= _LABEL_MAX
            and not any(a.currency is not None for a in _amounts(line(i)))
        )

    def pay_heading(i):
        s = line(i)
        return label(i) and bool(_PAY_HEADING.search(s)) and not s.endswith((".", "!", "?"))

    def zone_heading(i):
        s = line(i)
        return label(i) and bool(_PAY_ZONE.search(s)) and not s.endswith((".", "!", "?"))

    i = 0
    while i < len(spans):
        if (
            label(i)
            and (fig := _figures_only(line(i + 1)))
            and (not _LEADING_BULLET.match(line(i + 1)) or pay_heading(i) or zone_heading(i))
        ):
            # "Minimum <x>" + figure, then "Maximum <x>" + figure: one range
            lo_m = _MIN_LABEL.fullmatch(line(i))
            if (
                lo_m
                and len(fig) == 1
                and i + 3 < len(spans)
                and label(i + 2)
                and (hi_m := _MAX_LABEL.fullmatch(line(i + 2)))
                and hi_m.group("rest").lower() == lo_m.group("rest").lower()
                and (hi_fig := _figures_only(line(i + 3)))
                and len(hi_fig) == 1
            ):
                lo_txt = _LEADING_BULLET.sub("", line(i + 1))
                hi_txt = _LEADING_BULLET.sub("", line(i + 3))
                read = f"{lo_m.group('rest')} {lo_txt} - {hi_txt}"
                quote = text[spans[i][0] : spans[i + 3][1]].strip()
                yield read, quote, False
                i += 4
                continue
            quote = text[spans[i][0] : spans[i + 1][1]].strip()
            read = f"{line(i)}\n{_LEADING_BULLET.sub('', line(i + 1))}"
            # a range in brackets alone under a heading (job 71)
            heading = (
                len(fig) == 2
                and line(i + 1).startswith("(")
                and line(i + 1).endswith(")")
                and _HEADING.fullmatch(line(i))
            )
            yield read, quote, bool(heading)
            i += 2
            continue
        if (
            pay_heading(i)
            and i + 2 < len(spans)
            and label(i + 1)
            and _PAY_SUBLABEL.fullmatch(line(i + 1))
            and _figures_only(line(i + 2))
        ):
            quote = text[spans[i][0] : spans[i + 2][1]].strip()
            read = f"{line(i)}\n{line(i + 1)}\n{_LEADING_BULLET.sub('', line(i + 2))}"
            yield read, quote, False
            i += 3
            continue
        if pay_heading(i) and i + 1 < len(spans):
            nxt = line(i + 1)
            nxt_found = _amounts(nxt)
            if (
                _PAY_PROSE.search(nxt)
                and any(a.currency is not None for a in nxt_found)
                and not PAY_WORDS.search(nxt)
                and not ONE_OFF.search(nxt)
                and not _other_money(nxt, nxt_found)
            ):
                quote = text[spans[i][0] : spans[i + 1][1]].strip()
                yield quote, quote, False
                i += 2
                continue
        if (
            zone_heading(i)
            and i + 2 < len(spans)
            and label(i + 1)
            and (pay_heading(i + 1) or _PAY_SUBLABEL.fullmatch(line(i + 1)))
            and _figures_only(line(i + 2))
        ):
            quote = text[spans[i][0] : spans[i + 2][1]].strip()
            read = f"{line(i)}\n{line(i + 1)}\n{_LEADING_BULLET.sub('', line(i + 2))}"
            yield read, quote, False
            i += 3
            continue
        if zone_heading(i) and i + 1 < len(spans):
            nxt = line(i + 1)
            nxt_found = _amounts(nxt)
            if (
                any(a.currency is not None for a in nxt_found)
                and PAY_WORDS.search(nxt)
                and not ONE_OFF.search(nxt)
                and not _other_money(nxt, nxt_found)
            ):
                quote = text[spans[i][0] : spans[i + 1][1]].strip()
                read = f"{line(i)}\n{_LEADING_BULLET.sub('', nxt)}"
                yield read, quote, False
                i += 2
                continue
        yield line(i), line(i), False
        i += 1


def _is_trainee_stipend(sentence: str, money: list) -> bool:
    """True when a stipend or allowance sentence may be trainee or hourly pay rather than a
    perk (HIR-895, HIR-1175). An hourly stipend/allowance is always pay. When interns or
    trainees are named, a bare stipend/allowance ("Interns receive a stipend of $8,000 per
    month plus a travel allowance") is pay, whereas a named perk stipend/allowance ("wellness
    stipend", "home office stipend", "lunch allowance") is still a perk when its figures are
    below MONTH_MIN or it is offered to general staff as well."""
    if not _STIPEND.search(sentence):
        return False
    if _HOURLY_PAY.search(sentence):
        return True
    if not _TRAINEE_PAY.search(sentence):
        return False
    if _STIPEND.search(_PERK_STIPEND.sub("", sentence)):
        return True
    return not (
        all(a.value is not None and a.value < MONTH_MIN for a in money)
        or _GENERAL_STAFF.search(sentence) is not None
    )


def _other_money(sentence: str, found: list) -> bool:
    """True when the sentence names no pay and its money is the company's (every amount in
    millions or billions) or a perk budget (HIR-822): it states no salary and blocks none."""
    if PAY_WORDS.search(sentence):
        return False
    money = [a for a in found if a.currency is not None]
    if all(_scaled(sentence, found, a) for a in money):
        return True
    return (
        all(a.value is not None and a.value < YEAR_MIN for a in money)
        and _PERK_MONEY.search(sentence) is not None
        and _PERK_THING.search(sentence) is not None
        and not _PERK_NOT.search(sentence)
        and not _is_trainee_stipend(sentence, money)
    )


def _scaled(sentence: str, found: list, a: _Amount) -> bool:
    """True when `a` is in millions or billions, itself or as the first end of a range that is
    ("$10-15 million"). "€60.000 M/W/D" is not: only a number below 1,000 is scaled."""
    if a.value is None or a.value >= 1000 or a.k:
        return False
    if _SCALE.match(sentence, a.end):
        return True
    b = next((x for x in found if x.start >= a.end), None)
    return (
        b is not None
        and _BETWEEN.fullmatch(sentence[a.end : b.start]) is not None
        and _SCALE.match(sentence, b.end) is not None
    )


def _is_yearly_statement(sentence: str, a: _Amount, b: _Amount | None) -> bool:
    """True when `a` (or the range `a`..`b`) is a year's salary: 20,000 or more, or at least
    YEAR_MIN with a year word in its own clause (HIR-924)."""
    hi = b.value if b is not None else a.value
    lo = a.value
    if hi is None:
        return False
    if b is not None and b.k and not a.k and lo is not None and lo < 1000:
        lo *= 1000
    if hi >= YEAR_FROM:
        return True
    if hi < YEAR_MIN or (lo is not None and lo < YEAR_MIN):
        return False
    end = b.end if b is not None else a.end
    stop = _CLAUSE_END.search(sentence, end)
    after = sentence[end : stop.start() if stop else len(sentence)]
    before = sentence[: a.start]
    cut = [m.end() for m in _CLAUSE_END.finditer(before)]
    before = before[cut[-1] :] if cut else before
    year_words = next(words for name, words in PERIOD_WORDS if name == "year")
    return bool(year_words.search(before) or year_words.search(after))


def _without_holiday_beside(judged: str, sentence: str, statements: list, pay_named: bool) -> str:
    """`judged` (a prefix of `sentence` as NOT_PAY will see it) without holiday money named
    beside a salary (_HOLIDAY_BESIDE), HIR-924. At or after the last figure, exclusion
    mentions always drop ("Salary: €4,500 per month, excluding 8% holiday pay"), and additive
    mentions drop only when no inclusion word stands in `sentence[last:]` ("£25 per hour plus
    holiday pay", "Gehalt: 4.500 € pro Monat zzgl. Urlaubs- und Weihnachtsgeld" drop;
    "Salary: €60,000 per year (including base salary and Christmas bonus)" stays). Before a
    figure, only exclusion mentions drop, and only when all figures are a year's salary
    (20,000 or more, or a year word in their clause: "The salary range excluding 8% holiday
    pay is: €53.900—€72.900") and the figures are still called pay without it. In every other
    position the mention stays."""
    last = max((b or a).end for a, b in statements)
    can_drop_before = all(_is_yearly_statement(sentence, a, b) for a, b in statements) and bool(
        pay_named or PAY_WORDS.search(_HOLIDAY_BESIDE.sub("", sentence))
    )
    tail_has_incl = bool(_HOLIDAY_INCL.search(sentence[last:]))

    def _keep_or_drop(m: re.Match) -> str:
        if m.start() >= last:
            return "" if (m.group("excl") or not tail_has_incl) else m.group(0)
        return "" if (m.group("excl") and can_drop_before) else m.group(0)

    return _HOLIDAY_BESIDE.sub(_keep_or_drop, judged)


# An unsigned second pay figure in the same salary sentence ("$120,000 - $150,000 and 200,000
# for senior staff", HIR-1176) means the sentence states more than one pay, while bare years
# (2026), counts (30 days, 50,000 employees), street numbers, zip codes and 401k stay ignored.
_PAY_JOIN = re.compile(
    r"\s*(?:,|;|/|&|\b(?:and|or|und|oder|en|of)\b)(?:\s*(?:up\s+to|bis\s+zu|from|ab))?\s*",
    re.I,
)
_NON_PAY_UNIT = re.compile(
    r"\s*\+?\s*(?:%|\b(?:(?!(?:for|at|in|per|as|if|to|with|from|f(?:ü|ue)r|bei)\b)[A-Za-zÀ-ÿ-]+\s+){0,2}"
    r"(?:days?|hours?|hrs?|months?|years?|yrs?|weeks?|tage\w*|stunden|monate\w*|jahre\w*"
    r"|employees?|people|users?|customers?|clients?|engineers?|members?|companies|patients|students"
    r"|mitarbeiter\w*|kunden|nutzer\w*|sq\.?\s*ft|km|miles?|meters?)\b)",
    re.I,
)


def _has_unsigned_pay(sentence: str, found: list[_Amount], statements: list[tuple]) -> bool:
    """True when `found` holds an unsigned number (outside `statements`) that states another
    pay figure in the same sentence, such as '200,000' in '$120,000 - $150,000 and 200,000 for
    senior staff' (HIR-1176)."""
    used = {id(x) for pair in statements for x in pair if x is not None}
    unused = [a for a in found if id(a) not in used and a.currency is None and a.value is not None]
    if not unused:
        return False
    stmt_ends = [(b or a).end for a, b in statements]
    has_monthly = any(
        (b or a).value is not None and MONTH_RANGE[0] <= (b or a).value < YEAR_FROM
        for a, b in statements
    )
    i = 0
    while i < len(unused):
        a = unused[i]
        raw = sentence[a.start : a.end]
        if raw.lower().replace(" ", "") == "401k" or _scaled(sentence, found, a):
            i += 1
            continue
        if _NON_PAY_UNIT.match(sentence, a.end):
            i += 1
            continue
        b = unused[i + 1] if i + 1 < len(unused) else None
        if b is not None and _BETWEEN.fullmatch(sentence[a.end : b.start]):
            lo = a.value * 1000 if b.k and not a.k and a.value < 1000 else a.value
            if (
                not _NON_PAY_UNIT.match(sentence, b.end)
                and not _scaled(sentence, found, b)
                and YEAR_MIN <= lo <= b.value
            ):
                return True
            i += 2
            continue
        has_sep = "," in raw or "." in raw
        is_year = not has_sep and not a.k and 1900 <= a.value <= 2100
        if is_year:
            i += 1
            continue
        prev = max((e for e in stmt_ends if e <= a.start), default=None)
        joined = prev is not None and _PAY_JOIN.fullmatch(sentence[prev : a.start]) is not None
        if joined and (has_sep or a.k or a.value % 500 == 0):
            if a.value >= YEAR_MIN or (has_monthly and a.value >= MONTH_RANGE[0]):
                return True
        if a.value >= YEAR_FROM and (has_sep or a.k):
            return True
        i += 1
    return False


def _read_sentence(sentence: str, places, pay_named: bool = False, need_pay_word: bool = True):
    """The salary one sentence states, None when it states no money, _UNREADABLE when it
    states money this module will not turn into a salary. `pay_named`: the posting's layout
    already says the figures are pay (_units), so no pay word is needed. `need_pay_word`
    False reads figures that name no pay, for read_pay's check that they only repeat a
    salary read elsewhere (HIR-808)."""
    base = _base_before_bonus(sentence, places)
    if base is not None:
        sentence, pay_named = base, True  # a bonus in percent on top (HIR-940)
    found = _amounts(sentence)
    money = [a for a in found if a.currency is not None]
    if not money:
        return None
    if ONE_OFF.search(sentence) and not SALARY_NAMED.search(sentence):
        return None  # a one-off bonus or a perk in kind, not a salary (HIR-808)
    if not pay_named and _other_money(sentence, found):
        return None  # company money or a perk budget, not a salary (HIR-822)
    # Pair each amount with the one after it when only a range word stands between: the
    # sign may sit on either end ("64.000 - 104.000 €", "€4500 - €5500").
    statements, i = [], 0
    while i < len(found):
        a = found[i]
        b = found[i + 1] if i + 1 < len(found) else None
        joined = b is not None and _BETWEEN.fullmatch(sentence[a.end : b.start]) is not None
        if joined and (a.currency is not None or b.currency is not None):
            statements.append((a, b))
            i += 2
        elif a.currency is not None:
            statements.append((a, None))
            i += 1
        else:
            i += 1  # a bare number: a year, a count, a street number
    if _has_unsigned_pay(sentence, found, statements):
        return _UNREADABLE
    judged = _PERK_BARE.sub(
        "",
        _without_holiday_beside(_without_add_on(sentence, money), sentence, statements, pay_named),
    )
    if not (pay_named or PAY_WORDS.search(sentence) or not need_pay_word) or NOT_PAY.search(judged):
        return _UNREADABLE
    readings = set()
    for a, b in statements:
        cur = {x.currency for x in (a, b) if x is not None and x.currency is not None}
        if len(cur) != 1 or False in cur:
            return _UNREADABLE
        currency = cur.pop()
        if b is None:
            lo = hi = a.value
            if _is_floor(sentence, a):
                return _UNREADABLE  # a floor with no ceiling
            if _RANGE_OPEN.search(sentence[: a.start]) or _RANGE_GOES_ON.match(sentence[a.end :]):
                return _UNREADABLE  # one end of a range whose other end is cut or unreadable
            if _UP_TO.search(sentence[: a.start]):
                lo = None
        else:
            if a.plus or b.plus:
                return _UNREADABLE
            lo, hi = a.value, b.value
            if b.k and not a.k and lo is not None and lo < 1000:
                lo *= 1000  # "$150-200K"
            elif lo is not None and hi is not None and lo < 1000 and hi >= YEAR_FROM:
                # "$200—$350,000" (job 300, HIR-781): the bottom lost its thousands; which
                # figure was meant is a guess, so the range is not read
                return _UNREADABLE
        if hi is None or (lo is None and b is not None):
            return _UNREADABLE
        if hi <= 0 or (lo is not None and not 0 < lo <= hi):
            return _UNREADABLE
        last = b if b is not None else a
        period = _period(sentence, lo, hi, a.start, last.end)
        if (
            period is None
            or too_small_for_a_year(lo, hi, period)
            or too_big_for_period(lo, hi, period)
        ):
            return _UNREADABLE
        readings.add((lo, hi, currency, period))
    if len(readings) != 1:
        return _UNREADABLE
    if not _fits(named_places(sentence), places):
        return _UNREADABLE  # pay for another place than the job's
    if _unnamed_zone(sentence, places):
        return _UNREADABLE  # pay labelled for a zone without places covering the job (HIR-827)
    if not _currency_fits(next(iter(readings))[2], places):
        return _UNREADABLE  # pay in money none of the job's places uses
    span = (statements[0][0].start, max(x.end for s in statements for x in s if x is not None))
    return readings.pop(), span


# A range with no currency that calls itself base pay or salary (HIR-1002, job 4374): the pay
# word touches the figures, before them ("Base salary range: 200,000 - 300,000") or after
# them ("200K–300K base at Senior level"), and what follows is the end of the phrase or a
# word about pay. So "200K–300K users", "a customer base of 200K–300K", "200K–300K base
# users" and "salary data for 200K–300K people" name no pay.
_UNSIGNED_LABEL = re.compile(
    r"\b(?:base\s+(?:salary|pay)|salary)(?:\s+range)?(?:\s+(?:is|of))?\s*[:\-–—]?\s*$", re.I
)
_UNSIGNED_NAMED = re.compile(r"\s*(?:base(?:\s+(?:salary|pay))?|salary)\b", re.I)
_UNSIGNED_END = re.compile(
    r"\s*(?:$|[.,;)(+]|plus\b|per\s+(?:year|annum)\b|a\s+year\b|/\s?y(?:ea)?r\b|annual|yearly\b"
    r"|p\.\s?a\b|depending\b|based\s+on\b|DOE\b|at\s+(?:[\w-]+\s+){1,2}level\b)",
    re.I,
)
# Another currency named anywhere in the posting: the bare figures may be in it.
_CURRENCY_NAMED = re.compile(
    r"[€£¥₹₩₪₺₫₱฿]|\b(?:EUR|GBP|CHF|" + "|".join(FOREIGN) + r"|MXN|BRL|ILS|AED|HKD|CNY|RMB)\b"
    r"|\b(?i:euros?|rupees?|lakhs?|lpa|pesos?|yen|francs?|sterling"
    r"|(?:canadian|australian|singapore)\s+dollars?)\b"
)


_UNSIGNED_SINGLE_END = re.compile(
    r"\s*(?:$|[.,;)(+:\-–—/]|plus\b|per\s+(?:year|annum)\b|a\s+year\b|/\s?y(?:ea)?r\b|annual"
    r"|yearly\b|p\.\s?a\b|depending\b|based\s+on\b|DOE\b|at\s+(?:[\w-]+\s+){1,2}level\b|for\b)",
    re.I,
)
# Location metadata lines in the posting text ("Location: San Francisco, CA; Toronto, Canada",
# "Locations: San Francisco, Tel Aviv", HIR-1080).
_LOCATION_LINE = re.compile(
    r"^[ \t]*(?:[•\-*]\s*)?(?:\*\*)?(?:(?:work|job|office|role|position)\s+)?locations?"
    r"(?:\*\*)?\s*[:\-–—]\s*(.*)$",
    re.I | re.M,
)
_NON_US_LOCATION = re.compile(
    r"\b(?:global|worldwide|international|apac|latam|emea"
    r"|south\s+korea|korea|seoul|taiwan|taipei|hong\s+kong|china|beijing|shanghai|shenzhen"
    r"|uae|dubai|abu\s+dhabi|new\s+zealand|auckland|wellington"
    r"|argentina|buenos\s+aires|colombia|bogot[aá]|chile|santiago|mexico\s+city"
    r"|s[aã]o\s+paulo|rio\s+de\s+janeiro|philippines|manila|vietnam|indonesia|jakarta"
    r"|thailand|bangkok|malaysia|kuala\s+lumpur|south\s+africa|cape\s+town|ukraine|kyiv)\b",
    re.I,
)


_US_STATE_NAMES = tuple(
    sorted((k for k, v in _PARENT.items() if v == "United States"), key=len, reverse=True)
)
_US_STATE_ABBRS = (
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN",
    "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH",
    "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
    "VT", "VA", "WA", "WV", "WI", "WY",
)  # fmt: skip
_US_COMPOUND_PLACE = re.compile(r"\bNew\s+(?:Mexico|England)\b", re.I)
_US_CITY_WORD = rf"(?!(?i:or|and)\b)[{_LATIN_ALPHA}][{_LATIN_ALPHA}.'-]*"
_US_CITY_STATE = re.compile(
    rf"\b(?P<city>{_US_CITY_WORD}(?:[ \t]+{_US_CITY_WORD}){{0,2}}),[ \t]*"
    r"(?:(?i:" + "|".join(re.escape(s) for s in _US_STATE_NAMES) + r")\b"
    r"|(?P<abbr>" + "|".join(_US_STATE_ABBRS) + r")(?![A-Za-z$]))"
)
# 2-letter US state abbreviations that collide with ISO-2 country codes (HIR-1080):
# "Toronto, CA", "Tel Aviv, IL", "Bangalore, IN", "Berlin, DE", "Buenos Aires, AR",
# "Bogota, CO", "Jakarta, ID" must not be stripped as US cities.
_ISO2_COLLISION_COUNTRY = {
    "CA": "Canada",
    "IL": "Israel",
    "IN": "India",
    "DE": "Germany",
    "AR": "Argentina",
    "CO": "Colombia",
    "ID": "Indonesia",
}
_ISO2_EXTRA_CITIES = {
    "CA": re.compile(r"\b(?:waterloo|edmonton|winnipeg|qu[eé]bec|halifax)\b", re.I),
    "IL": re.compile(r"\b(?:jerusalem|haifa|herzliya|ramat\s+gan|petah\s+tikva)\b", re.I),
    "IN": re.compile(r"\b(?:delhi|new\s+delhi|chennai|gurgaon|gurugram|noida|kolkata)\b", re.I),
    "AR": re.compile(r"\b(?:buenos\s+aires|c[oó]rdoba|rosario)\b", re.I),
    "CO": re.compile(r"\b(?:bogot[aá]|medell[ií]n|cali)\b", re.I),
    "ID": re.compile(r"\b(?:jakarta|bandung|surabaya|bali)\b", re.I),
}


def _known_places(text: str) -> set[str]:
    """Places in `text` from the known-place list and US state codes (without `_unknown_places`,
    so work-mode words in brackets like "(In-Person)" or "(Headquarters)" are not taken for
    foreign cities)."""
    found = {name for name, rx in _PLACE_RE if rx.search(text)}
    found |= {_STATE_CODES[m.group(1)] for m in _STATE_CODE_RE.finditer(text)}
    return found


def _strip_us_city_state(m: re.Match[str]) -> str:
    """Replace a US `<City>, <State>` span with a space, except when the 2-letter code is an
    ISO-2 country code (`CA`, `IL`, `IN`, `DE`, `AR`, `CO`, `ID`) and the city belongs to that
    country (HIR-1080)."""
    abbr = m.group("abbr")
    if abbr in _ISO2_COLLISION_COUNTRY:
        city = m.group("city")
        country = _ISO2_COLLISION_COUNTRY[abbr]
        if any(country in _lineage(p) for p in _known_places(city)):
            return f" {country} "
        extra = _ISO2_EXTRA_CITIES.get(abbr)
        if extra and extra.search(city):
            return f" {country} "
    return " "


def _has_non_us_place(loc: str | None) -> bool:
    """True when a location string (`job.location_raw` or a Location: line in the posting)
    names a place outside the United States (HIR-1080). US `<City>, <State>` spans (such as
    "Cambridge, MA", "Dublin, CA", "Paris, TX") and US compound regions ("New Mexico",
    "New England") are stripped first so US homonym cities and substrings ("Mexico",
    "England") never count as foreign places."""
    if not loc or not loc.strip():
        return False
    cleaned = _US_CITY_STATE.sub(_strip_us_city_state, loc)
    cleaned = _US_COMPOUND_PLACE.sub(" ", cleaned)
    if _NON_US_LOCATION.search(cleaned):
        return True
    return any("United States" not in _lineage(p) for p in _known_places(cleaned))


def _text_location_lines(text: str) -> list[str]:
    """Values of explicit Location: / Locations: metadata lines in `text`."""
    lines = text.splitlines()
    out: list[str] = []
    for i, line in enumerate(lines):
        m = _LOCATION_LINE.match(line)
        if not m:
            continue
        val = m.group(1).strip()
        if not val and i + 1 < len(lines):
            val = lines[i + 1].strip()
        if val and len(val) <= 160:
            out.append(val)
    return out


def _unsigned_units(text: str) -> list[str]:
    """Sentences of `text` for `_read_unsigned`, joining a short pay label on its own line
    with the line of bare figures right below it ("Base salary range:\\n200,000 - 300,000",
    HIR-1080), and keeping a preceding zone heading with its unsigned salary line(s)
    ("Zone 1\\nBase salary range: 200,000 - 300,000", HIR-827)."""
    spans = [(s, e) for s, e in _sentences(text) if text[s:e].strip()]

    def line(i):
        return text[spans[i][0] : spans[i][1]].strip()

    def own_line(i):
        before = i == 0 or "\n" in text[spans[i - 1][1] : spans[i][0]]
        return before and i + 1 < len(spans) and "\n" in text[spans[i][1] : spans[i + 1][0]]

    def bare_figures_line(i):
        nxt = line(i)
        nxt_amounts = _amounts(nxt)
        prefix = nxt[: nxt_amounts[0].start] if nxt_amounts else ""
        return (
            bool(nxt_amounts)
            and all(a.currency is None for a in nxt_amounts)
            and not _UP_TO.sub("", _FLOOR.sub("", prefix)).strip(" ([")
        )

    def unsigned_label(i):
        cur = line(i)
        return (
            own_line(i)
            and len(cur) <= _LABEL_MAX
            and bool(_UNSIGNED_LABEL.search(cur))
            and not _amounts(cur)
        )

    def zone_heading(i):
        s = line(i)
        return (
            own_line(i)
            and len(s) <= _LABEL_MAX
            and not any(a.currency is not None for a in _amounts(s))
            and bool(_PAY_ZONE.search(s))
            and not s.endswith((".", "!", "?"))
        )

    out: list[str] = []
    i = 0
    while i < len(spans):
        if zone_heading(i):
            if i + 2 < len(spans) and unsigned_label(i + 1) and bare_figures_line(i + 2):
                out.append(text[spans[i][0] : spans[i + 2][1]].strip())
                i += 3
                continue
            if bare_figures_line(i + 1):
                out.append(text[spans[i][0] : spans[i + 1][1]].strip())
                i += 2
                continue
            nxt = line(i + 1)
            nxt_ranges = _unsigned_ranges(nxt)
            if nxt_ranges and any(
                _UNSIGNED_NAMED.match(nxt, b.end) or _UNSIGNED_LABEL.search(nxt[: a.start])
                for a, b, _, _ in nxt_ranges
            ):
                out.append(text[spans[i][0] : spans[i + 1][1]].strip())
                i += 2
                continue
        if unsigned_label(i) and bare_figures_line(i + 1):
            out.append(text[spans[i][0] : spans[i + 1][1]].strip())
            i += 2
            continue
        out.append(line(i))
        i += 1
    return out


def _unsigned_ranges(sentence: str) -> list[tuple]:
    """The (first, last, low, high) of each range in thousands that has no currency."""
    found, out = _amounts(sentence), []
    for a, b in zip(found, found[1:]):
        if a.currency is not None or b.currency is not None or a.value is None or b.value is None:
            continue
        if not _BETWEEN.fullmatch(sentence[a.end : b.start]):
            continue
        lo = a.value * 1000 if b.k and not a.k and a.value < 1000 else a.value
        if YEAR_FROM <= lo <= b.value:
            out.append((a, b, lo, b.value))
    return out


def _has_unsigned_single(sentence: str, range_spans: set[tuple[int, int]]) -> bool:
    """True when `sentence` holds a standalone unsigned yearly pay figure outside any unsigned
    range (another level's pay like "350K base at Staff level" or "Staff level: up to 400K
    base", HIR-1080)."""
    for a in _amounts(sentence):
        if (
            a.currency is not None
            or a.value is None
            or a.value < YEAR_FROM
            or (a.start, a.end) in range_spans
        ):
            continue
        named = _UNSIGNED_NAMED.match(sentence, a.end)
        if named and _UNSIGNED_SINGLE_END.match(sentence, named.end()):
            return True
        before = sentence[: a.start]
        before_base = _UP_TO.sub("", _FLOOR.sub("", before))
        if _UNSIGNED_LABEL.search(before_base) and _UNSIGNED_SINGLE_END.match(sentence, a.end):
            return True
        if (
            (_UP_TO.search(before) or _FLOOR.search(before))
            and PAY_WORDS.search(sentence)
            and _UNSIGNED_SINGLE_END.match(sentence, a.end)
        ):
            return True
    return False


def _read_unsigned(text: str, places, location_raw: str | None = None) -> Pay | None:
    """The yearly US dollar salary of a posting that gives it with no currency (HIR-1002),
    or None. read_pay asks only when no figure with a currency states or may state pay.
    Every place of the job must be in the US (including untracked cities in `location_raw`
    or a Location: line, HIR-1080), and the posting must hold one range in thousands and no
    other unsigned pay figure: a second range or single figure may be another level's pay."""
    if not places or not all("United States" in _lineage(p) for p in places):
        return None
    if _has_non_us_place(location_raw) or any(
        _has_non_us_place(loc) for loc in _text_location_lines(text)
    ):
        return None
    if _CURRENCY_NAMED.search(text):
        return None
    units = _unsigned_units(text)
    ranges = []
    for unit in units:
        unit_ranges = _unsigned_ranges(unit)
        range_spans = {(x.start, x.end) for a, b, _, _ in unit_ranges for x in (a, b)}
        if _has_unsigned_single(unit, range_spans):
            return None
        for r in unit_ranges:
            ranges.append((unit, *r))
    if len({r[3:] for r in ranges}) != 1:
        return None
    for sentence, a, b, lo, hi in ranges:
        named = _UNSIGNED_NAMED.match(sentence, b.end)
        if not named and not _UNSIGNED_LABEL.search(sentence[: a.start]):
            continue
        if a.plus or b.plus or not _UNSIGNED_END.match(sentence, named.end() if named else b.end):
            continue
        if NOT_PAY.search(_without_add_on(sentence, [a, b])):
            return None
        all_amounts = _amounts(text)
        if any(_is_tc_amount(text, all_amounts, i) for i in range(len(all_amounts))):
            return None
        where = named_places(sentence)
        if (
            not all(_fits(where, [p]) for p in places)
            or _unnamed_zone(sentence, places)
            or _period(sentence, lo, hi, a.start, b.end) != "year"
        ):
            return None
        quote = _quote(sentence, a.start, named.end() if named else b.end)
        if states_total_pay(text, quote):
            return None
        return Pay(lo, hi, "USD", "year", quote)
    return None


QUOTE_MAX = 240


def _quote(sentence: str, start: int, end: int) -> str:
    """The sentence, or for a long one the words around its amounts: always a piece of the
    posting, character for character, holding the figures it was read from. A sentence the
    feed glued to the one before is quoted from the glue on."""
    cut = max((m.end() for m in _GLUE.finditer(sentence, 0, start)), default=0)
    sentence, start, end = sentence[cut:], start - cut, end - cut
    if len(sentence) <= QUOTE_MAX:
        return sentence.strip()
    room = max(0, QUOTE_MAX - (end - start))
    lo = max(0, start - room * 2 // 3)
    hi = min(len(sentence), end + room // 3)
    if lo > 0 and " " in sentence[lo:start]:
        lo = sentence.index(" ", lo) + 1
    if hi < len(sentence) and " " in sentence[end:hi]:
        hi = sentence.rindex(" ", end, hi)
    return sentence[lo:hi].strip()


def read_pay(text: str, places=None, location_raw: str | None = None) -> Pay | None:
    """The one salary the posting states for a job in `places` (geo.CITIES names or
    "Remote (EU)"), or None (see the module docstring). Pay a sentence ties to another
    place gives None; with no places given, any sentence that names a place does.
    `location_raw` is the raw location string from the job board so untracked foreign
    cities stop an unsigned US-dollar reading (HIR-1080)."""
    if not isinstance(text, str) or not text:
        return None
    stated = []  # (reading, quote, places the sentence names, is_remote), in posting order
    repeats = set()  # readings of figures that name no pay ("- • €45K – €58K", job 279)
    for sentence, quoted, pay_named in _units(text):
        r = _read_sentence(sentence, places, pay_named)
        if r is None:
            continue
        if r is _UNREADABLE:
            bare = _read_sentence(sentence, places, pay_named, need_pay_word=False)
            if not isinstance(bare, tuple):
                return None
            repeats.add(bare[0])
            continue
        reading, span = r
        quote = _quote(sentence, *span) if sentence == quoted else quoted
        stated.append((reading, quote, named_places(quoted), bool(_REMOTE_LINE.search(quoted))))
    if not stated:
        return None if repeats else _read_unsigned(text, places, location_raw)
    if len({x[0] for x in stated}) > 1:
        stated = _most_specific(stated, places)
        if stated is None:
            return None
    reading, quote, _, _ = stated[0]
    if repeats - {reading}:
        return None  # figures with no pay word that are not the salary: money of some other kind
    if states_total_pay(text, quote):
        return None  # "(including base salary and commission)" right after the figures
    lo, hi, currency, period = reading
    if too_small_for_a_salary(lo, hi, period, text):
        return None  # an extra, not a salary: "On-call pay: €500 per month" (HIR-924)
    return Pay(lo, hi, currency, period, quote)


@dataclass(frozen=True)
class PayBand:
    place: str
    zone_label: str | None
    min: int | None
    max: int
    currency: str
    period: str
    quote: str


def _zone_label(sentence: str) -> str | None:
    """Normalized zone label such as 'Zone 1' or 'Zone A', or None."""
    m = _PAY_ZONE.search(sentence)
    if not m:
        return None
    parts = " ".join(m.group(0).replace("-", " ").split()).split(" ", 1)
    if len(parts) != 2:
        return None
    return f"Zone {parts[1].upper()}"


def _place_depth(place: str, ancestor: str) -> int | None:
    """Lineage distance from `place` up to `ancestor` (0 = exact match), or None."""
    cur = "EU" if place == "Remote (EU)" else place
    depth = 0
    seen: set[str] = set()
    while cur and cur not in seen:
        if cur == ancestor:
            return depth
        seen.add(cur)
        cur = _PARENT.get(cur)
        depth += 1
    return None


def _base_before_bonus_any(sentence: str) -> str | None:
    """Like `_base_before_bonus`, but allows any single known place in the line."""
    m = _BASE_THEN_BONUS.fullmatch(sentence)
    if not m:
        return None
    place = m.group("place").strip()
    if not any(rx.fullmatch(place) for _, rx in _PLACE_RE):
        return None
    figures = _figures_only(m.group("range"))
    if figures is None or len(figures) != 2:
        return None
    signs = {a.currency for a in figures if a.currency is not None}
    if m.group("code") and signs != {CURRENCY[m.group("code")]}:
        return None
    return m.group("base")


def _strip_iso2_country_collisions(m: re.Match[str]) -> str:
    """Strip colliding ISO-2 `<Code>` suffix (without injecting `<Country>`) so foreign cities
    like 'Toronto, CA', 'Waterloo, CA', 'Jerusalem, IL', 'Bogotá, CO', or 'Berlin, DE' never
    match US state codes or widen to the entire country (HIR-1080, HIR-1288)."""
    abbr = m.group("abbr")
    if abbr in _ISO2_COLLISION_COUNTRY:
        city = m.group("city")
        country = _ISO2_COLLISION_COUNTRY[abbr]
        if any(country in _lineage(p) for p in _known_places(city)):
            return city
        extra = _ISO2_EXTRA_CITIES.get(abbr)
        if extra and extra.search(city):
            return city
    return m.group(0)


def _band_named_places(sentence: str) -> set[str]:
    """Narrowed places in `sentence` with the HIR-1080 ISO-2 collision guard applied."""
    cleaned = _US_CITY_STATE.sub(
        _strip_iso2_country_collisions, unicodedata.normalize("NFC", sentence)
    )
    return _narrowest(named_places(cleaned))


def _has_iso2_collision(sentence: str) -> bool:
    """True when `sentence` contains a `<City>, <ISO2>` foreign city stripped by the guard."""
    normalized = unicodedata.normalize("NFC", sentence)
    return any(
        _strip_iso2_country_collisions(m) != m.group(0) for m in _US_CITY_STATE.finditer(normalized)
    )


def _read_band_sentence(sentence: str, pay_named: bool):
    """Read one sentence/unit for `read_pay_bands` without filtering to a single job place.
    Returns `(reading, span, named, zone)` or `None` (no pay) or `_UNREADABLE`."""
    base = _base_before_bonus_any(sentence)
    if base is not None:
        sentence, pay_named = base, True
    found = _amounts(sentence)
    money = [a for a in found if a.currency is not None]
    if not money:
        return None
    if ONE_OFF.search(sentence) and not SALARY_NAMED.search(sentence):
        return None
    if not pay_named and _other_money(sentence, found):
        return None
    zone = _zone_label(sentence)
    named = _band_named_places(sentence)
    # A zone line explicitly naming sub-country places (cities/US states) needs no separate
    # "salary" word ("Zone 1 (San Francisco, New York): $210,300 - $273,400").
    specific_zone = zone is not None and any(p in _PARENT and _PARENT[p] != "EU" for p in named)
    if specific_zone:
        pay_named = True
    statements, i = [], 0
    while i < len(found):
        a = found[i]
        b = found[i + 1] if i + 1 < len(found) else None
        joined = b is not None and _BETWEEN.fullmatch(sentence[a.end : b.start]) is not None
        if joined and (a.currency is not None or b.currency is not None):
            statements.append((a, b))
            i += 2
        elif a.currency is not None:
            statements.append((a, None))
            i += 1
        else:
            i += 1
    if _has_unsigned_pay(sentence, found, statements):
        return _UNREADABLE
    judged = _PERK_BARE.sub(
        "",
        _without_holiday_beside(_without_add_on(sentence, money), sentence, statements, pay_named),
    )
    if not (pay_named or PAY_WORDS.search(sentence)) or NOT_PAY.search(judged):
        return _UNREADABLE
    readings = set()
    for a, b in statements:
        cur = {x.currency for x in (a, b) if x is not None and x.currency is not None}
        if len(cur) != 1 or False in cur:
            return _UNREADABLE
        currency = cur.pop()
        if b is None:
            lo = hi = a.value
            if _is_floor(sentence, a):
                return _UNREADABLE
            if _RANGE_OPEN.search(sentence[: a.start]) or _RANGE_GOES_ON.match(sentence[a.end :]):
                return _UNREADABLE
            if _UP_TO.search(sentence[: a.start]):
                lo = None
        else:
            if a.plus or b.plus:
                return _UNREADABLE
            lo, hi = a.value, b.value
            if b.k and not a.k and lo is not None and lo < 1000:
                lo *= 1000
            elif lo is not None and hi is not None and lo < 1000 and hi >= YEAR_FROM:
                return _UNREADABLE
        if hi is None or (lo is None and b is not None):
            return _UNREADABLE
        if hi <= 0 or (lo is not None and not 0 < lo <= hi):
            return _UNREADABLE
        last = b if b is not None else a
        period = _period(sentence, lo, hi, a.start, last.end)
        if (
            period is None
            or too_small_for_a_year(lo, hi, period)
            or too_big_for_period(lo, hi, period)
        ):
            return _UNREADABLE
        readings.add((lo, hi, currency, period))
    if len(readings) != 1:
        return _UNREADABLE
    span = (statements[0][0].start, max(x.end for s in statements for x in s if x is not None))
    return readings.pop(), span, named, zone


_PAY_BLOCK_INTRO = re.compile(
    r"\b(?:pay|salary|salaries|compensation)\s+ranges?\b.{0,60}\bbelow\b", re.I
)


def read_pay_bands(text: str, places=None, location_raw: str | None = None) -> list[PayBand]:
    """Per-city and/or per-named-zone salary bands when a multi-city posting explicitly maps
    places or named zones to bands (HIR-1288).

    Guarantees:
      - Returns `[]` for single-city jobs (`places` given with fewer than 2 distinct places) so
        single-city jobs stay identical.
      - Returns `[]` for unnamed pay zones (where the posting does not name sub-country cities
        or US states for the zone; HIR-827).
      - Returns `[]` if any money sentence in the posting is unreadable (non-base, OTE, total
        comp, floor, mixed currency, etc.) or if a place maps to conflicting bands at the same
        specificity.
      - Returns `[]` when there are no named zones and all stated readings are identical
        (ordinary single-salary postings stay on `job_facts.salary_*`).
    """
    del location_raw  # reserved to match read_pay's signature; bands always require a currency
    if not isinstance(text, str) or not text:
        return []
    unique_places = list(dict.fromkeys(places)) if places is not None else None
    if unique_places is not None and len(unique_places) < 2:
        return []
    stated = []  # (reading, quote, named, zone)
    in_pay_block = False
    for sentence, quoted, pay_named in _units(text):
        found = _amounts(sentence)
        has_money = any(a.currency is not None for a in found)
        if not has_money:
            if _PAY_HEADING.search(sentence) and len(sentence) <= _LABEL_MAX:
                in_pay_block = True
            elif _PAY_BLOCK_INTRO.search(sentence):
                in_pay_block = True
            elif not sentence.strip().endswith(":") and len(sentence.strip()) > 0:
                in_pay_block = False
            continue
        unit_named = _band_named_places(sentence)
        block_pay_named = pay_named or (
            in_pay_block
            and (bool(unit_named) or _has_iso2_collision(sentence))
            and not _other_money(sentence, found)
        )
        r = _read_band_sentence(sentence, block_pay_named)
        if r is None:
            continue
        if r is _UNREADABLE:
            return []
        reading, span, named, zone = r
        quote = _quote(sentence, *span) if sentence == quoted else quoted
        if states_total_pay(text, quote):
            return []
        lo, hi, cur, per = reading
        if too_small_for_a_salary(lo, hi, per, text):
            return []
        stated.append((reading, quote, named, zone))
        in_pay_block = True
    if not stated:
        return []
    # Drop unnamed zones (HIR-827): a zone label without sub-country cities/US states never
    # produces a band for any city.
    scoped = []
    for reading, quote, named, zone in stated:
        if zone is not None:
            specific = {p for p in named if p in _PARENT and _PARENT[p] != "EU"}
            if not specific:
                continue
            scoped.append((reading, quote, specific, zone))
        elif named:
            scoped.append((reading, quote, named, None))
    if not scoped:
        return []
    # Determine which places to emit bands for.
    if unique_places is not None:
        targets = unique_places
    else:
        targets = sorted(
            {p for _, _, named, _ in scoped for p in named if p in _PARENT and _PARENT[p] != "EU"}
        )
        if len(targets) < 2:
            return []
    # Map each target place to its narrowest matching reading(s).
    out: list[PayBand] = []
    for place in targets:
        matches = []
        for reading, quote, named, zone in scoped:
            depths = [d for n in named if (d := _place_depth(place, n)) is not None]
            if depths:
                matches.append((min(depths), reading, quote, zone))
        if not matches:
            continue
        best_depth = min(m[0] for m in matches)
        best = [m for m in matches if m[0] == best_depth]
        readings = {m[1] for m in best}
        if len(readings) != 1:
            return []  # conflicting bands for the same place at the same specificity
        reading = best[0][1]
        if not _currency_fits(reading[2], [place]):
            continue
        zone_labels = {m[3] for m in best if m[3] is not None}
        if len(zone_labels) > 1:
            return []  # conflicting zone labels for the same place
        zone_label = next(iter(zone_labels), None)
        quote = best[0][2]
        out.append(
            PayBand(
                place=place,
                zone_label=zone_label,
                min=reading[0],
                max=reading[1],
                currency=reading[2],
                period=reading[3],
                quote=quote,
            )
        )
    if not out:
        return []
    all_readings = {s[0] for s in stated}
    has_zone = any(b.zone_label is not None for b in out)
    # Ordinary single-salary postings (no zone label and one reading everywhere) stay on job_facts.
    if not has_zone and len(all_readings) < 2:
        return []
    # When no places were explicitly supplied, require at least 2 bands unless a named zone exists.
    if unique_places is None and not has_zone and len(out) < 2:
        return []
    return out


def _narrowest(named: set[str]) -> set[str]:
    """Drop enclosing places that only qualify a narrower place in the same sentence:
    "Munich, Germany" names Munich and "San Jose, CA" names San Jose, not all of Germany
    or California (HIR-926)."""
    if len(named) < 2:
        return named
    ancestors = set().union(*(_lineage(p) - {p} for p in named))
    return named - ancestors


def _covers_all(named: set[str], places) -> bool:
    """True when every place in `places` is covered by at least one place in `named`
    (the place itself or an enclosing region such as its state, country, or EU, HIR-926)."""
    return all(any(n in _lineage("EU" if p == "Remote (EU)" else p) for n in named) for p in places)


def _most_specific(stated: list, places=None) -> list | None:
    """Of several different salaries, the one tied to the narrowest place, or None. Every
    sentence here already fits the job's places (_read_sentence), so a posting that gives
    "The U.S. pay range is $139,000 - $257,550" and "In California, the pay range is
    $177,900 - $257,550" for a San Jose job means the California range (HIR-771 follow-up,
    Adobe 1575, 2605, 2786). One salary wins when it applies to every one of the job's
    places (HIR-926) and every sentence stating another salary names no place, or only
    places that hold one of the winner's places (a country around its state). For a
    Remote (EU)-only job, a "rest of Europe" / EU or remote line wins over an office
    city's line, and an office city's line never beats another city or a remote line
    (HIR-925). Anything else (two cities, two ranges with no place) is two salaries:
    None."""
    if places and set(places) == {"Remote (EU)"}:
        for reading, _, named, is_remote in stated:
            if not ("EU" in named or (is_remote and not named)):
                continue
            if all(
                r == reading or (bool(n) and "EU" not in n and not (rem and not n))
                for r, _, n, rem in stated
            ):
                return [x for x in stated if x[0] == reading]
        return None
    narrowed = [(r, _narrowest(n)) for r, _, n, _ in stated]
    seen = set()
    for reading, _ in narrowed:
        if reading in seen:
            continue
        seen.add(reading)
        named = set().union(*(n for r, n in narrowed if r == reading))
        if not named:
            continue
        if places and not _covers_all(named, places):
            continue
        around = {
            a for p in named for a in _lineage(p) - {p} if not (named & (_lineage(a) - {a}))
        } - named
        if all(r == reading or not n or n <= around for r, n in narrowed):
            return [x for x in stated if x[0] == reading]
    return None


_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})


def _norm_ws(s: str) -> str:
    return " ".join(s.translate(_DASHES).split()).lower()


_LINE_BULLET = re.compile(r"(?m)^\s*(?:" + _BULLET + r")+")


def _states_floor_in(words: str, value: int) -> bool:
    words = _LINE_BULLET.sub("", words)
    found = _amounts(words)
    for i, a in enumerate(found):
        if a.currency is None or a.value != value:
            continue
        before = found[i - 1] if i > 0 else None
        after = found[i + 1] if i + 1 < len(found) else None
        if (after is not None and _BETWEEN.fullmatch(words[a.end : after.start])) or (
            before is not None and _BETWEEN.fullmatch(words[before.end : a.start])
        ):
            continue  # one end of a range
        if _is_floor(words, a):
            return True
    return False


def states_floor(quote: str | None, value: int | None, text: str | None = None) -> bool:
    """True when the pay `quote` states `value` as where pay starts, with no top:
    "$110,000 + depending on qualifications" (job 3735), "starts at $90K+", "ab 60.000 €",
    "over €60,000", "€60,000 or more", "Minimum salary: $120,000" (HIR-923).
    Such a figure is not a salary: storing it as both ends shows a fixed pay the posting
    never states (HIR-689). A figure that is one end of a range ("$90K – $110K", "from
    €60,000 to €80,000") is not a floor, and neither is one with extras on top
    ("€90k + equity"). When `text` is given and `quote` itself does not hold the floor words
    (an over-short quote like "€60,000" from "from €60,000 a year." or "Minimum Pay Range\\n
    €60,000", HIR-1176), the surrounding unit(s) in `text` are checked too."""
    if not isinstance(quote, str) or value is None:
        return False
    if _states_floor_in(quote, value):
        return True
    if not isinstance(text, str) or not quote.strip():
        return False
    q = quote.strip()
    units = list(_units(text))
    matches = [read for read, quoted, _ in units if q in quoted]
    if not matches:
        nq = _norm_ws(q)
        matches = [read for read, quoted, _ in units if nq in _norm_ws(quoted)]
    return bool(matches) and all(_states_floor_in(read, value) for read in matches)


def states_unnamed_zone(text: str | None, quote: str | None, places=None) -> bool:
    """True when the pay `quote` (or every unit of `text` holding it, across both `_units`
    and `_unsigned_units`) labels the salary with a pay zone ("Zone 1 Pay Range", "Zone A:",
    "US Zone 1", HIR-827) without naming cities or US states that cover every one of
    `places`. Checking the surrounding unit(s) in `text` first handles both an over-short
    quote ("$219,765—$302,220 USD" under "Zone 1 Pay Range") and a short quote cut inside a
    sentence that did name the zone's cities."""
    if not isinstance(quote, str) or not quote.strip():
        return False
    if isinstance(text, str):
        q = quote.strip()
        nq = _norm_ws(q)
        found_any = False
        for pairs in (
            [(read, quoted) for read, quoted, _ in _units(text)],
            [(u, u) for u in _unsigned_units(text)],
        ):
            matches = [read for read, quoted in pairs if q in quoted]
            if not matches:
                matches = [read for read, quoted in pairs if nq in _norm_ws(quoted)]
            if matches:
                found_any = True
                if all(_unnamed_zone(read, places) for read in matches):
                    return True
        if found_any:
            return False
    return _unnamed_zone(quote, places)


def _is_floor(words: str, a) -> bool:
    """True when the single figure `a` in `words` is given as where pay starts: "$90K+",
    "from €60,000", "over €60,000", "Minimum salary: $120,000", "€60,000 or more" (HIR-923)."""
    return bool(a.plus or _FLOOR.search(words[: a.start]) or _FLOOR_AFTER.match(words, a.end))


def _is_tc_amount(words: str, found: list, i: int) -> bool:
    """True when amount `found[i]` (or the range it is one end of) is labelled "TC"."""
    a = found[i]
    if _TC_AFTER.match(words, a.end) or _TC_BEFORE.search(words[: a.start]):
        return True
    if i > 0 and _BETWEEN.fullmatch(words[found[i - 1].end : a.start]):
        if _TC_BEFORE.search(words[: found[i - 1].start]):
            return True
    if i + 1 < len(found) and _BETWEEN.fullmatch(words[a.end : found[i + 1].start]):
        if _TC_AFTER.match(words, found[i + 1].end):
            return True
    return False


def _called_tc(text, quote: str) -> bool:
    """True when a figure of the pay `quote` is called "TC" in the quote or elsewhere in the
    posting (HIR-940, job 2979: the quote "Up to £750k+" under the line "£750k+ TC";
    HIR-1080: "TC: £300k", "TC up to £300k", "£300k (TC)", "Up to £300k in TC",
    "£300k/year TC", "£300,000 per year TC"). A quote that names a base figure is not judged:
    "£150k base, £250k TC" states one."""
    if re.search(r"\bbase\b", quote, re.I):
        return False
    values = {a.value for a in _amounts(quote) if a.currency is not None}
    for words in (quote, text if isinstance(text, str) else ""):
        found = _amounts(words)
        if any(
            a.currency is not None and a.value in values and _is_tc_amount(words, found, i)
            for i, a in enumerate(found)
        ):
            return True
    return False


def states_total_pay(text: str, quote: str | None) -> bool:
    """True when the pay `quote` (from the posting `text`) says it is a total, not base
    pay: OTE, on-target earnings, or "including … commission" (HIR-722), a band covering
    "base and equity" or "including equity" (HIR-1061, job 428), or a figure labelled
    "total (cash) compensation" (HIR-771), in the quote itself, the sentence that holds
    it, or the sentence right after. The "total compensation" wording does not count when
    the pay sentence calls its figure base salary or base pay: that is a separate base
    figure, and the total is what it is part of. A figure the posting calls "TC" anywhere
    is a total too (_called_tc, HIR-940). A quote not found in the text as written is judged
    on its own words."""
    if not isinstance(quote, str) or not quote:
        return False
    if TOTAL_PAY.search(quote) or _states_equity_total(quote) or _called_tc(text, quote):
        return True
    if not isinstance(text, str) or (at := text.find(quote)) < 0:
        return bool(TOTAL_COMP.search(quote)) and not BASE_NAMED.search(quote)
    spans = list(_sentences(text))
    for i, (start, end) in enumerate(spans):
        if end < at or start > at + len(quote):
            continue
        own = text[start:end]
        base = BASE_NAMED.search(own) or BASE_NAMED.search(quote)
        after = text[slice(*spans[i + 1])] if i + 1 < len(spans) else ""
        if TOTAL_PAY.search(own + " " + after):
            return True
        if _states_equity_total(own) or (
            _states_equity_total(after) and _POINTS_BACK.search(after)
        ):
            return True
        if base:
            continue
        # In the sentence after, "total compensation" counts only when it speaks of the
        # figure ("This range is total cash compensation"): Adobe's next sentence, "for
        # sales roles starting salaries are expressed as total target compensation", is
        # about other roles, not this range (HIR-771 follow-up, jobs 1575, 2605, 2786).
        if TOTAL_COMP.search(own) or (TOTAL_COMP.search(after) and _POINTS_BACK.search(after)):
            return True
    return False
