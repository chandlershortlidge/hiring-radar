"""The facts the opened job shows above its skills (HIR-545): a short reading of its own.

Does: ask the model, once per posting, for a two-sentence summary, up to three duties,
and four plain facts — work mode, years of experience, salary, the degree's field — each
with a quote from the posting; validate the answer; store it in `job_facts`. Reads the
open jobs that have no facts of the current version, one call each or as one Message
Batch, and says what that will cost before it runs.

Does NOT: touch skills, seniority, German, degree level or production experience. Those
stay with the skill reading (app/extract.py), whose instructions, version and scores this
module never changes. That is the reason it is a reading of its own: asking the skill
reader for more would change its prompt, which is on Chandler's list, and set off a full
re-read. Nor does it decide how a fact is worded on the page; the frontend does.

Invariants:
  - Every fact but the summary and duties is backed by a quote found in the posting text,
    or it is None. None means "the posting does not say" and is shown as "Not specified".
    A fact whose quote is missing or not in the text is dropped, never kept as a guess.
  - Numbers are sane or dropped: years 0–40 with min <= max; salary positive with
    min <= max and a known currency and period. A salary may have a max and no min
    ("Up to £90,000", HIR-570); never a min with no max (a single figure is both).
  - The stored salary is base pay: a model salary whose quote, or the sentence right
    after it, calls the figure OTE or says it includes commission (HIR-722), or labels it
    "total (cash) compensation" (HIR-771), is dropped. So is a single figure its quote
    gives as a floor ("$110,000 + depending on qualifications", HIR-689, job 3735): where
    pay starts is not a fixed salary. So is a yearly salary below 10,000 ("USD 121, per
    year", a figure the job board cut off; HIR-822, job 4209).
  - When the model's answer carries no usable salary, the rule-based pay reader
    (app/pay_text.py, HIR-689) fills it if the posting's money says one thing; the model's
    salary, when it passes the checks, is never replaced.
  - A job holds one row, the latest reading; `facts_version` says which reading made it,
    and a job whose row has another version is read again.
  - Only open, long-enough, non-legacy jobs are queued; a closed job keeps
    whatever it has. A job named by id (a hand-added posting) is read whatever its state.
  - A failed reading stores nothing and is reported, not raised; re-running is safe.
"""

import hashlib
import json
import os
import sqlite3
import time
from dataclasses import dataclass, field

from app.extract import DEFAULT_MODEL, _norm, extraction_input, make_client
from app.html_text import clean_posting_text
from app.ingest import now_iso
from app.pay_text import (
    PayBand,
    read_pay,
    read_pay_bands,
    states_floor,
    states_total_pay,
    states_unnamed_zone,
    too_big_for_period,
    too_small_for_a_year,
)
from app.pay_text_v1 import read_pay as read_pay_v1
from app.queries import MIN_TEXT_CHARS, open_clause, public_clause
from app.reread_cost import Tokens, price_eur

# The cap on the model's answer. At 1024, 822 of 857 queued jobs (mostly longer, German
# postings) stopped at the cap and stored nothing, every night (HIR-642). This is the same
# model as the skill reading, whose cap was measured at 8192 because Haiku writes longer
# answers than its output needs (app/extract.py, HIR-223/HIR-368). A cap costs only the
# tokens the model writes, so jobs that finished under 1024 cost and read the same. Not
# part of facts_version: changing it re-reads no stored job.
MAX_TOKENS = 8192
WORK_MODES = ("on_site", "hybrid", "remote")
CURRENCIES = ("USD", "EUR", "GBP", "CHF")
PERIODS = ("year", "month", "hour")
MAX_DUTIES = 3
SUMMARY_MAX = 400
DUTY_MAX = 160
FIELD_MAX = 60
BATCH_POLL_INTERVAL_S = 20
# Tokens of one reading, until enough readings are stored to average: the posting (about
# 1,200 tokens at the median 4,800 characters) plus the instructions, and a short answer.
ESTIMATE = Tokens(input=1_900, output=300)

PROMPT = """\
You read one job posting and record what a job seeker scans for first. Call record_facts \
exactly once.

- summary: two short plain sentences on what the role is and what the team or company does. \
No praise, no buzzwords, no requirements. Write in English even if the posting is not.
- duties: the three most important things the person will do, each a short phrase starting \
with a verb ("Build retrieval pipelines for search"). Paraphrase the posting's own duties; \
never invent one. Fewer than three if the posting lists fewer. English.
- For every other field: fill it only when the posting states it, and copy the exact words \
that state it into its *_signal field, character for character. If the posting does not \
state it, leave the value and its signal null. Never infer.
- work_mode: on_site, hybrid or remote. A posting that offers several (e.g. "remote or \
hybrid") is hybrid. "Remote within <country>" is remote.
- years_min / years_max: years of professional experience asked for. "6+ years" is min 6, \
max null. "3-5 years" is 3 and 5. When several are given, use the overall one for the role.
- salary_min / salary_max: base salary as whole numbers in salary_currency per \
salary_period. A single figure is both min and max, but "up to X" with no lower figure \
is min null, max X. When the posting lists a range per \
location, use the range for the job's location given below. Ignore bonus, equity and OTE \
on top.
- education_field: the subject of the degree asked for, in 2-5 words \
("Computer Science or related", "a quantitative field"). Null if no subject is named.
"""


def _nullable(t: str) -> dict:
    return {"type": [t, "null"]}


def _nullable_enum(values) -> dict:
    # A nullable enum must be anyOf: the API rejects an enum inside a union `type` (extract.py).
    return {"anyOf": [{"type": "string", "enum": list(values)}, {"type": "null"}]}


TOOL = {
    "name": "record_facts",
    "description": "Record the job's summary, duties and stated facts.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "summary": {"type": "string"},
            "duties": {"type": "array", "items": {"type": "string"}},
            "work_mode": _nullable_enum(WORK_MODES),
            "work_mode_signal": _nullable("string"),
            "years_min": _nullable("integer"),
            "years_max": _nullable("integer"),
            "years_signal": _nullable("string"),
            "salary_min": _nullable("integer"),
            "salary_max": _nullable("integer"),
            "salary_currency": _nullable_enum(CURRENCIES),
            "salary_period": _nullable_enum(PERIODS),
            "salary_signal": _nullable("string"),
            "education_field": _nullable("string"),
            "education_signal": _nullable("string"),
        },
        "required": [
            "summary",
            "duties",
            "work_mode",
            "work_mode_signal",
            "years_min",
            "years_max",
            "years_signal",
            "salary_min",
            "salary_max",
            "salary_currency",
            "salary_period",
            "salary_signal",
            "education_field",
            "education_signal",
        ],
    },
}


class FactsError(RuntimeError):
    """The call did not produce one usable record_facts answer."""


@dataclass(frozen=True)
class Facts:
    summary: str | None = None
    duties: tuple[str, ...] = ()
    work_mode: str | None = None
    work_mode_signal: str | None = None
    years_min: int | None = None
    years_max: int | None = None
    years_signal: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    salary_signal: str | None = None
    education_field: str | None = None
    education_signal: str | None = None
    usage: dict = field(default_factory=dict, compare=False)


def facts_version(model: str = DEFAULT_MODEL) -> str:
    blob = json.dumps({"prompt": PROMPT, "tool": TOOL, "model": model}, sort_keys=True)
    return "f1-" + hashlib.sha256(blob.encode()).hexdigest()[:10]


def build_request(
    title: str | None, text: str, place: str | None, model: str = DEFAULT_MODEL
) -> dict:
    where = f"The job's location: {place}." if place else "The job's location is not known."
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": [{"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}}],
        "tools": [TOOL],
        "tool_choice": {"type": "auto"},
        "messages": [
            {
                "role": "user",
                "content": f"{where}\n\n<job_posting>\n{extraction_input(title, text)}\n</job_posting>",
            }
        ],
    }


# --- validation -------------------------------------------------------------------


# Long dashes and the minus sign, read as a plain hyphen when a quote is looked up: the
# model often copies "$28—$68" as "$28-$68", and the pay line was then dropped as a quote
# the posting never says (HIR-570).
_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})


def _quote(signal, text: str) -> str | None:
    if not isinstance(signal, str):
        return None
    signal = signal.strip()
    found = _norm(signal.translate(_DASHES)) in _norm(text.translate(_DASHES))
    return signal if signal and found else None


def _short(value, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value if value and len(value) <= limit else None


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_facts(data: dict, text: str, places=None, location_raw: str | None = None) -> Facts:
    """Validate one answer against the posting it came from; drop anything unsupported.
    `places` are the job's places, for the rule-based pay reader (app/pay_text.py);
    `location_raw` is the raw location string from the job board so untracked foreign
    cities stop an unsigned US-dollar reading (HIR-1080)."""
    summary = _short(data.get("summary"), SUMMARY_MAX)
    duties = tuple(
        d
        for d in (
            _short(x, DUTY_MAX)
            for x in (data.get("duties") or [])
            if isinstance(data.get("duties"), list)
        )
        if d
    )[:MAX_DUTIES]

    mode, mode_sig = data.get("work_mode"), _quote(data.get("work_mode_signal"), text)
    if mode not in WORK_MODES or not mode_sig:
        mode, mode_sig = None, None

    ymin, ymax, ysig = (
        _int(data.get("years_min")),
        _int(data.get("years_max")),
        _quote(data.get("years_signal"), text),
    )
    if (
        not ysig
        or ymin is None
        or not 0 <= ymin <= 40
        or (ymax is not None and not ymin <= ymax <= 40)
    ):
        ymin = ymax = ysig = None

    smin, smax = _int(data.get("salary_min")), _int(data.get("salary_max"))
    cur, period = data.get("salary_currency"), data.get("salary_period")
    ssig = _quote(data.get("salary_signal"), text)
    cleaned = clean_posting_text(text)
    floor_text = cleaned if ssig and _quote(ssig, cleaned) else text
    if smin is not None and smax is None:
        smax = smin
    if (
        not ssig
        or cur not in CURRENCIES
        or period not in PERIODS
        or smax is None
        or smax <= 0
        or (smin is not None and not 0 < smin <= smax)
        # a total with commission, not base pay: "£80,000 - 125,000 OTE" (HIR-722)
        or states_total_pay(text, ssig)
        # a floor with no top, not a fixed salary: "$110,000 + depending on ..." (HIR-689);
        # check the surrounding posting text when the model's quote is too short (HIR-1176)
        or (smin == smax and states_floor(ssig, smax, floor_text))
        # a figure too small to be a year's pay: "USD 121, per year" (HIR-822)
        or too_small_for_a_year(smin, smax, period)
        # a year's salary said to be per month or per hour: "€70,000 a month" (HIR-922)
        or too_big_for_period(smin, smax, period)
        # a pay range tied to an unnamed zone: "Zone 1 Pay Range" (HIR-827, job 2043)
        or states_unnamed_zone(floor_text, ssig, places)
    ):
        smin = smax = cur = period = ssig = None
    if smax is None and (pay := read_pay(cleaned, places, location_raw=location_raw)) is not None:
        # The model left pay empty, or gave one this check dropped (a period it did not
        # name, HIR-689): the rule-based reader fills it when the posting's money says one
        # thing, quoted from the posting like every other fact.
        smin, smax, cur, period, ssig = pay.min, pay.max, pay.currency, pay.period, pay.quote

    efield, esig = (
        _short(data.get("education_field"), FIELD_MAX),
        _quote(data.get("education_signal"), text),
    )
    if not efield or not esig:
        efield = esig = None

    return Facts(
        summary,
        duties,
        mode,
        mode_sig,
        ymin,
        ymax,
        ysig,
        smin,
        smax,
        cur,
        period,
        ssig,
        efield,
        esig,
    )


def facts_from_message(response, text: str, places=None, location_raw: str | None = None) -> Facts:
    if getattr(response, "stop_reason", None) in ("max_tokens", "refusal"):
        raise FactsError(f"call did not complete: stop_reason={response.stop_reason!r}")
    blocks = [
        b
        for b in response.content
        if getattr(b, "type", None) == "tool_use" and b.name == TOOL["name"]
    ]
    if len(blocks) != 1:
        raise FactsError(f"expected one {TOOL['name']} call, got {len(blocks)}")
    facts = parse_facts(dict(blocks[0].input), text, places, location_raw=location_raw)
    if not facts.summary and not facts.duties:
        raise FactsError("answer carried no summary and no duties")
    usage = getattr(response, "usage", None)
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    )
    return Facts(
        **{**facts.__dict__, "usage": {k: getattr(usage, k, None) for k in keys} if usage else {}}
    )


# --- the queue --------------------------------------------------------------------


def _pending_where(version: str, now: str, job_ids: list[int] | None) -> tuple[str, list]:
    stale = "NOT EXISTS (SELECT 1 FROM job_facts f WHERE f.job_id = j.id AND f.facts_version = ?)"
    if job_ids is not None:
        return f"j.id IN ({','.join('?' * len(job_ids))}) AND {stale}", [*job_ids, version]
    open_rule, open_params = open_clause(now)
    return (
        f"{open_rule} AND {stale} AND length(j.description_text) >= {MIN_TEXT_CHARS}"
        " AND (j.extracted_version IS NULL OR j.extracted_version != 'legacy')",
        [*open_params, version],
    )


def pending_jobs(
    conn: sqlite3.Connection,
    version: str,
    now: str | None = None,
    job_ids: list[int] | None = None,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    if job_ids is not None and not job_ids:
        return []
    where, params = _pending_where(version, now or now_iso(), job_ids)
    sql = (
        f"SELECT j.id, j.title, j.description_text, j.city, j.location_raw FROM job j WHERE {where} ORDER BY j.id"
        + (f" LIMIT {int(limit)}" if limit else "")
    )
    return conn.execute(sql, params).fetchall()


def store_pay_bands(conn: sqlite3.Connection, job_id: int, bands: list[PayBand]) -> bool:
    """Replace a job's active per-city/zone salary bands without deleting rows.

    Returns True if any row was inserted or updated, False when active rows already match
    `bands` (avoids bumping `data_version` on no-op reruns).
    """
    existing = {
        r["place"]: (
            r["zone_label"],
            r["salary_min"],
            r["salary_max"],
            r["salary_currency"],
            r["salary_period"],
            r["salary_signal"],
        )
        for r in conn.execute(
            "SELECT place, zone_label, salary_min, salary_max, salary_currency,"
            " salary_period, salary_signal FROM job_pay_band"
            " WHERE job_id = ? AND active = 1",
            (job_id,),
        )
    }
    desired = {b.place: (b.zone_label, b.min, b.max, b.currency, b.period, b.quote) for b in bands}
    if existing == desired:
        return False
    for place in existing:
        if place not in desired:
            conn.execute(
                "UPDATE job_pay_band SET active = 0 WHERE job_id = ? AND place = ? AND active = 1",
                (job_id, place),
            )
    for b in bands:
        if existing.get(b.place) == desired[b.place]:
            continue
        conn.execute(
            "INSERT INTO job_pay_band (job_id, place, zone_label, salary_min, salary_max,"
            " salary_currency, salary_period, salary_signal, active)"
            " VALUES (?,?,?,?,?,?,?,?,1)"
            " ON CONFLICT(job_id, place) DO UPDATE SET"
            " zone_label = excluded.zone_label, salary_min = excluded.salary_min,"
            " salary_max = excluded.salary_max, salary_currency = excluded.salary_currency,"
            " salary_period = excluded.salary_period, salary_signal = excluded.salary_signal,"
            " active = 1",
            (job_id, b.place, b.zone_label, b.min, b.max, b.currency, b.period, b.quote),
        )
    return True


def store(
    conn: sqlite3.Connection,
    job_id: int,
    facts: Facts,
    version: str,
    model: str,
    pay_bands: list[PayBand] | None = None,
) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO job_facts (job_id, facts_version, model, read_at, summary, duties,"
            " work_mode, work_mode_signal, years_min, years_max, years_signal, salary_min, salary_max,"
            " salary_currency, salary_period, salary_signal, education_field, education_signal, usage)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                version,
                model,
                now_iso(),
                facts.summary,
                json.dumps(list(facts.duties)),
                facts.work_mode,
                facts.work_mode_signal,
                facts.years_min,
                facts.years_max,
                facts.years_signal,
                facts.salary_min,
                facts.salary_max,
                facts.salary_currency,
                facts.salary_period,
                facts.salary_signal,
                facts.education_field,
                facts.education_signal,
                json.dumps(facts.usage),
            ),
        )
        if pay_bands is not None:
            store_pay_bands(conn, job_id, pay_bands)


# The version a row carries when only its salary was written, by the rule-based pay reader
# and not by a reading (HIR-689). It is never the current version, so the job stays queued
# for its full reading, which replaces the row (and keeps the pay: parse_facts falls back to
# the same reader).
SALARY_ONLY_VERSION = "salary-only"
SALARY_ONLY_MODEL = "rules"


def _shown_text(title: str | None, description: str) -> str:
    """The posting as the site shows it (queries.job_detail), title on top. Postings stored
    before ingest cleaned markup still hold tags, and "<span>€74.000</span><span>&mdash;
    </span><span>€100.100 EUR</span>" reads as two figures, not a range (HIR-822, job 1587)."""
    return extraction_input(title, clean_posting_text(description))


@dataclass(frozen=True)
class SalaryFill:
    job_id: int
    min: int | None
    max: int
    currency: str
    period: str
    quote: str
    new_row: bool  # the job had no facts row; one holding only the salary was added

    def line(self) -> str:
        lo = "" if self.min is None else f"{self.min:,}–"
        how = "new salary-only row" if self.new_row else "salary added to its reading"
        return (
            f"{self.job_id} · {lo}{self.max:,} {self.currency} a {self.period}"
            f' · "{self.quote}" ({how})'
        )


def _places_for(conn: sqlite3.Connection, job_id: int, fallback_city: str | None) -> list[str]:
    """Every stored place for a job, or `[fallback_city]` when `job_place` has none.
    Keeps `fallback_city` first when it is still in `job_place`, then the rest sorted."""
    places = [
        p["place"]
        for p in conn.execute(
            "SELECT place FROM job_place WHERE job_id = ? ORDER BY place", (job_id,)
        )
    ]
    if not places:
        return [fallback_city] if fallback_city else []
    if fallback_city and fallback_city in places:
        return [fallback_city, *(p for p in places if p != fallback_city)]
    return places


def fill_stated_salaries(conn: sqlite3.Connection) -> list[SalaryFill]:
    """Give every stored job with no salary the one its posting states, as the rule-based
    pay reader reads it (app/pay_text.py). Only jobs the public site serves (open or closed;
    `queries.public_clause`): a hidden job cannot be checked against its posting through
    the public tools, so it is left as it is (HIR-689 round 2). Retired duplicates are
    never public. Reads, and quotes, the posting as the site shows it (_shown_text).
    Writes only the five salary columns of `job_facts`, or, for a job with
    no row, a row holding only those (SALARY_ONLY_VERSION). Never touches a salary that is
    there, any other column, or any other table. Does not commit: the caller decides."""
    public_rule, public_params = public_clause()
    rows = conn.execute(
        "SELECT j.id, j.title, j.description_text, j.city, j.location_raw,"
        " f.job_id AS has_row FROM job j"
        " LEFT JOIN job_facts f ON f.job_id = j.id"
        f" WHERE {public_rule} AND f.salary_max IS NULL"
        " AND j.description_text IS NOT NULL ORDER BY j.id",
        public_params,
    ).fetchall()
    out = []
    for r in rows:
        places = _places_for(conn, r["id"], r["city"])
        pay = read_pay(
            _shown_text(r["title"], r["description_text"]),
            places,
            location_raw=r["location_raw"],
        )
        if pay is None:
            continue
        values = (pay.min, pay.max, pay.currency, pay.period, pay.quote)
        if r["has_row"] is None:
            conn.execute(
                "INSERT INTO job_facts (job_id, facts_version, model, read_at, salary_min,"
                " salary_max, salary_currency, salary_period, salary_signal)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (r["id"], SALARY_ONLY_VERSION, SALARY_ONLY_MODEL, now_iso(), *values),
            )
        else:
            conn.execute(
                "UPDATE job_facts SET salary_min = ?, salary_max = ?, salary_currency = ?,"
                " salary_period = ?, salary_signal = ? WHERE job_id = ? AND salary_max IS NULL",
                (*values, r["id"]),
            )
        out.append(SalaryFill(r["id"], *values, new_row=r["has_row"] is None))
    return out


def fill_pay_bands(conn: sqlite3.Connection) -> dict[int, list[PayBand]]:
    """Populate `job_pay_band` for every public multi-city job whose posting explicitly maps
    cities or named zones to salary bands (HIR-1288). Soft-clears stale active bands when a
    job drops below 2 places, loses its bands, or leaves the public set. Skips unchanged rows
    so no-op reruns do not bump `data_version`. Never touches `job_facts` or deletes rows.
    Does not commit: the caller decides."""
    active_job_ids = {
        r[0] for r in conn.execute("SELECT DISTINCT job_id FROM job_pay_band WHERE active = 1")
    }
    public_rule, public_params = public_clause()
    rows = conn.execute(
        "SELECT j.id, j.title, j.description_text, j.city, j.location_raw FROM job j"
        f" WHERE {public_rule} AND j.description_text IS NOT NULL ORDER BY j.id",
        public_params,
    ).fetchall()
    out: dict[int, list[PayBand]] = {}
    for r in rows:
        job_id = r["id"]
        places = _places_for(conn, job_id, r["city"])
        if len(set(places)) < 2:
            if job_id in active_job_ids:
                store_pay_bands(conn, job_id, [])
                active_job_ids.discard(job_id)
            continue
        bands = read_pay_bands(
            _shown_text(r["title"], r["description_text"]),
            places,
            location_raw=r["location_raw"],
        )
        if not bands:
            if job_id in active_job_ids:
                store_pay_bands(conn, job_id, [])
                active_job_ids.discard(job_id)
            continue
        active_job_ids.discard(job_id)
        if store_pay_bands(conn, job_id, bands):
            out[job_id] = bands
    for stale_id in active_job_ids:
        store_pay_bands(conn, stale_id, [])
    return out


@dataclass(frozen=True)
class SalaryClear:
    job_id: int
    stored: tuple  # (min, max, currency, period) as stored
    quote: str  # the stored quote, the words the first reader took it from

    def line(self) -> str:
        lo, hi, cur, per = self.stored
        shown = f"{'' if lo is None else f'{lo:,}–'}{hi:,} {cur} a {per}"
        return f'{self.job_id} · {shown} · emptied · "{self.quote[:160]}"'


def clear_loose_salaries(conn: sqlite3.Connection) -> list[SalaryClear]:
    """Re-read, with the stricter pay reader (app/pay_text.py), every stored salary the
    first rule-based reader wrote (HIR-706), and empty the ones it leaves empty: pay that
    includes bonus or incentives, pay stated for another place, and the like. A salary
    counts as the first reader's (app/pay_text_v1.py) when that reader reads the posting
    to the same figures and the stored quote is a piece of its quote, i.e. of the same pay
    sentence: live, some of these were stored with a shorter cut of that sentence (2238,
    2573). A salary read from another sentence, or with other figures, is never touched,
    nor one the stricter reader still reads. Only jobs the public site serves, as
    fill_stated_salaries. Also empties any stored salary, whoever read it, whose own quote
    or the posting sentence right after it says the figure is a total with commission
    (OTE, on-target earnings, "including base salary and commission"; HIR-722, job 3680)
    or labels it "total (cash) compensation" (HIR-771, job 3842):
    such a figure is never base pay. And any stored single figure, whoever read it, whose
    quote gives it as a floor with no top ("$110,000 + depending on qualifications",
    HIR-689, job 3735): it was stored as a fixed salary the posting never states. And any stored yearly
    salary too small to be one ("USD 121, per year", HIR-822, job 4209), or any monthly or
    hourly one of 20,000 or more, a year's salary read with the wrong period (HIR-922), or
    any salary labelled for an unnamed pay zone ("Zone 1 Pay Range", HIR-827, job 2043). Writes
    only the five salary columns of `job_facts`, to NULL; no row and no job is ever deleted.
    Does not commit: the caller decides."""
    public_rule, public_params = public_clause()
    rows = conn.execute(
        "SELECT j.id, j.title, j.description_text, j.city, j.location_raw,"
        " f.salary_min, f.salary_max,"
        " f.salary_currency, f.salary_period, f.salary_signal FROM job j"
        " JOIN job_facts f ON f.job_id = j.id"
        f" WHERE {public_rule} AND f.salary_max IS NOT NULL"
        " AND j.description_text IS NOT NULL ORDER BY j.id",
        public_params,
    ).fetchall()
    out = []
    for r in rows:
        raw = extraction_input(r["title"], r["description_text"])
        shown = _shown_text(r["title"], r["description_text"])
        quote = r["salary_signal"]
        # A quote taken from the markup itself is not in the shown text: judge it where it is.
        text = shown if quote and _quote(quote, shown) else raw
        stored = (r["salary_min"], r["salary_max"], r["salary_currency"], r["salary_period"])
        places = _places_for(conn, r["id"], r["city"])
        floor = stored[0] == stored[1] and states_floor(r["salary_signal"], stored[1], text)
        small = too_small_for_a_year(stored[0], stored[1], stored[3]) or too_big_for_period(
            stored[0], stored[1], stored[3]
        )
        zone = states_unnamed_zone(text, r["salary_signal"], places)
        if not floor and not small and not zone and not states_total_pay(text, r["salary_signal"]):
            first = read_pay_v1(raw)  # what the first reader was given
            if first is None or (first.min, first.max, first.currency, first.period) != stored:
                continue
            if not r["salary_signal"] or r["salary_signal"] not in first.quote:
                continue
            if read_pay(shown, places, location_raw=r["location_raw"]) is not None:
                continue
        conn.execute(
            "UPDATE job_facts SET salary_min = NULL, salary_max = NULL, salary_currency = NULL,"
            " salary_period = NULL, salary_signal = NULL WHERE job_id = ?",
            (r["id"],),
        )
        out.append(SalaryClear(r["id"], stored, r["salary_signal"]))
    return out


@dataclass(frozen=True)
class PeriodRepair:
    job_id: int
    stored: tuple  # (min, max, currency, period) as stored
    now: tuple | None  # (min, max, currency, period) as read again, or None: left empty

    def line(self) -> str:
        def shown(v):
            lo, hi, cur, per = v
            return f"{'' if lo is None else f'{lo:,}–'}{hi:,} {cur} a {per}"

        after = "emptied" if self.now is None else f"now {shown(self.now)}"
        return f"{self.job_id} · {shown(self.stored)} · {after}"


def repair_wrong_period_salaries(conn: sqlite3.Connection) -> list[PeriodRepair]:
    """Every stored salary said to be per month or per hour whose figures are a year's
    (20,000 or more: "€70,000–90,000 a month", HIR-922) is emptied and the posting read
    again by the pay reader (app/pay_text.py), which now takes the period from the words
    next to the figures; what it reads is stored, with its quote, and otherwise the salary
    stays empty. Only jobs the public site serves, as fill_stated_salaries. Writes only the
    five salary columns of `job_facts` of those jobs; no row and no job is ever deleted.
    Does not commit: the caller decides."""
    public_rule, public_params = public_clause()
    rows = conn.execute(
        "SELECT j.id, j.title, j.description_text, j.city, j.location_raw,"
        " f.salary_min, f.salary_max,"
        " f.salary_currency, f.salary_period FROM job j JOIN job_facts f ON f.job_id = j.id"
        f" WHERE {public_rule} AND f.salary_max IS NOT NULL"
        " AND f.salary_period IN ('month', 'hour') ORDER BY j.id",
        public_params,
    ).fetchall()
    out = []
    for r in rows:
        stored = (r["salary_min"], r["salary_max"], r["salary_currency"], r["salary_period"])
        if not too_big_for_period(*stored[:2], stored[3]):
            continue
        pay = None
        if r["description_text"] is not None:
            places = _places_for(conn, r["id"], r["city"])
            pay = read_pay(
                _shown_text(r["title"], r["description_text"]),
                places,
                location_raw=r["location_raw"],
            )
        values = (
            (None,) * 5 if pay is None else (pay.min, pay.max, pay.currency, pay.period, pay.quote)
        )
        conn.execute(
            "UPDATE job_facts SET salary_min = ?, salary_max = ?, salary_currency = ?,"
            " salary_period = ?, salary_signal = ? WHERE job_id = ?",
            (*values, r["id"]),
        )
        out.append(PeriodRepair(r["id"], stored, None if pay is None else values[:4]))
    return out


def facts_for(conn: sqlite3.Connection, job_id: int) -> dict | None:
    """The stored facts of one job as the API returns them, or None if never read."""
    row = conn.execute("SELECT * FROM job_facts WHERE job_id = ?", (job_id,)).fetchone()
    if not row:
        return None
    out = {
        k: row[k]
        for k in row.keys()
        if k not in ("job_id", "usage", "model", "facts_version", "read_at")
    }
    out["duties"] = json.loads(row["duties"] or "[]")
    return out


# --- cost -------------------------------------------------------------------------


def mean_tokens(conn: sqlite3.Connection, sample: int = 200) -> Tokens | None:
    rows = conn.execute(
        "SELECT usage FROM job_facts WHERE usage IS NOT NULL ORDER BY read_at DESC LIMIT ?",
        (sample,),
    ).fetchall()
    usages = [json.loads(r["usage"]) for r in rows if r["usage"] not in (None, "{}")]
    if len(usages) < 20:
        return None
    n = len(usages)
    avg = lambda k: sum((u.get(k) or 0) for u in usages) / n  # noqa: E731
    return Tokens(
        avg("input_tokens"),
        avg("output_tokens"),
        avg("cache_read_input_tokens"),
        avg("cache_creation_input_tokens"),
    )


# A run whose estimate is above this reads nothing and says so: the catch-up of every open
# job is well under a euro on the cheapest model, so a figure this high means something
# changed (a dearer model, a flood of postings) and a person should look first.
RUN_CAP_EUR = 5.0


def estimate_eur(
    conn: sqlite3.Connection, n: int, model: str = DEFAULT_MODEL, batch: bool = True
) -> tuple[float, bool]:
    """(euros for n readings, whether the per-reading figure is measured rather than estimated)."""
    measured = mean_tokens(conn)
    return n * price_eur(measured or ESTIMATE, model, batch=batch), measured is not None


def cost_line(conn: sqlite3.Connection, model: str = DEFAULT_MODEL, batch: bool = True) -> str:
    n = len(pending_jobs(conn, facts_version(model)))
    eur, measured = estimate_eur(conn, n, model, batch)
    how = (
        "averaged over stored readings"
        if measured
        else "estimated, too few readings stored to average"
    )
    return (
        f"{n} open job{'' if n == 1 else 's'} to read for their summary and facts:"
        f" about €{eur:.2f} ({how}, {'batch' if batch else 'standard'} rate)"
    )


# --- running ----------------------------------------------------------------------


@dataclass
class FactsReport:
    attempted: int = 0
    succeeded: int = 0
    failed: list[tuple[int, str]] = field(default_factory=list)
    cost_eur: float = 0.0
    tokens: Tokens = field(default_factory=Tokens)
    model: str = ""
    skipped_over_cap: int = 0

    def line(self) -> str:
        return (
            f"facts: {self.succeeded}/{self.attempted} read, {len(self.failed)} failed,"
            f" €{self.cost_eur:.3f}"
        )


def _tokens(usage: dict) -> Tokens:
    return Tokens(
        usage.get("input_tokens") or 0,
        usage.get("output_tokens") or 0,
        usage.get("cache_read_input_tokens") or 0,
        usage.get("cache_creation_input_tokens") or 0,
    )


def default_call_fn(client=None):
    held = {"client": client}

    def call(request: dict):
        if held["client"] is None:
            held["client"] = make_client()
        return held["client"].messages.create(**request)

    return call


def default_batch_fn(client=None, poll_interval: float = BATCH_POLL_INTERVAL_S):
    from app.pipeline import BatchGone

    held = {"client": client}

    def _client():
        if held["client"] is None:
            held["client"] = make_client()
        return held["client"]

    def _until_ended(b, wait: bool = True):
        while b.processing_status != "ended":
            if not wait:
                return None
            time.sleep(poll_interval)
            b = _client().messages.batches.retrieve(b.id)
        return {item.custom_id: item.result for item in _client().messages.batches.results(b.id)}

    def call(requests: list[dict], on_submit=None) -> dict:
        b = _client().messages.batches.create(requests=requests)
        if on_submit is not None:
            on_submit(b.id)
        return _until_ended(b)

    def resume(batch_id: str, wait: bool = True) -> dict | None:
        import anthropic

        try:
            return _until_ended(_client().messages.batches.retrieve(batch_id), wait)
        except anthropic.NotFoundError as e:
            raise BatchGone(batch_id) from e

    call.resume = resume
    return call


def _apply(conn, row, response_or_exc, version, model, report, batch, log):
    report.attempted += 1
    if isinstance(response_or_exc, Exception):
        report.failed.append((row["id"], str(response_or_exc)))
        log(f"  facts failed for job {row['id']}: {response_or_exc}")
        return
    places = _places_for(conn, row["id"], row["city"])
    try:
        facts = facts_from_message(
            response_or_exc,
            extraction_input(row["title"], row["description_text"]),
            places,
            location_raw=row["location_raw"],
        )
    except FactsError as e:
        report.failed.append((row["id"], str(e)))
        log(f"  facts failed for job {row['id']}: {e}")
        return
    bands = read_pay_bands(
        _shown_text(row["title"], row["description_text"]),
        places,
        location_raw=row["location_raw"],
    )
    store(conn, row["id"], facts, version, model, pay_bands=bands)
    report.succeeded += 1
    if facts.usage:
        t = _tokens(facts.usage)
        report.tokens = report.tokens + t
        report.cost_eur += price_eur(t, model, batch=batch)


def _apply_batch_results(conn, rows, results, version, model, report, log, expected_hashes=None):
    from app.pipeline import _input_sha256

    for r in rows:
        expected_hash = expected_hashes.get(r["id"]) if expected_hashes is not None else None
        if expected_hash is not None:
            from app.db import LIVE_JOB

            cur = conn.execute(
                f"SELECT title, description_text FROM job WHERE {LIVE_JOB} AND id = ?", (r["id"],)
            ).fetchone()
            sent = (
                extraction_input(cur["title"], cur["description_text"]) if cur is not None else ""
            )
            if cur is None or _input_sha256(sent) != expected_hash:
                log(
                    f"  facts job {r['id']}: posting text changed since batch was sent;"
                    " skipping stale reading"
                )
                continue
        res = results.get(str(r["id"]))
        if res is None:
            outcome = RuntimeError("batch result missing for this job")
        elif res.type == "succeeded":
            outcome = res.message
        else:
            outcome = RuntimeError(f"batch item {res.type}")
        _apply(conn, r, outcome, version, model, report, True, log)


def resume_open_batches(
    conn: sqlite3.Connection, batch_fn, model: str, log, report: FactsReport, wait: bool = True
) -> set[int]:
    """Collect every facts batch an earlier run submitted and never applied (HIR-617)."""
    from app.pipeline import BatchGone, close_batch, open_batches

    resume = getattr(batch_fn, "resume", None)
    version = facts_version(model)
    in_flight: set[int] = set()
    for b in open_batches(conn, kind="facts"):
        batch_id, job_ids = b["batch_id"], json.loads(b["job_ids_json"])
        if resume is None:
            in_flight.update(job_ids)
            continue
        if b["version"] != version:
            log(f"  facts batch {batch_id}: read with an older facts version; closed unread")
            close_batch(conn, batch_id, "stale_version")
            continue
        try:
            results = resume(batch_id, wait)
        except BatchGone:
            log(
                f"  facts batch {batch_id}: Anthropic no longer has it;"
                f" its {len(job_ids)} jobs go back in the queue"
            )
            close_batch(conn, batch_id, "gone")
            continue
        if results is None:
            log(f"  facts batch {batch_id}: still processing; its {len(job_ids)} jobs wait for it")
            in_flight.update(job_ids)
            continue
        rows = pending_jobs(conn, version, job_ids=job_ids) if job_ids else []
        log(
            f"  facts batch {batch_id}: collecting {len(rows)}"
            f" reading{'' if len(rows) == 1 else 's'} from an earlier run"
        )
        raw_hashes = b["input_hashes_json"]
        expected_hashes = (
            {int(k): v for k, v in json.loads(raw_hashes).items()}
            if raw_hashes is not None
            else None
        )
        _apply_batch_results(
            conn, rows, results, version, model, report, log, expected_hashes=expected_hashes
        )
        close_batch(conn, batch_id, "applied")
    return in_flight


def switched_off() -> bool:
    """HIRING_RADAR_FACTS=off in the server's environment stops every facts reading: the
    switch that turns this recurring cost off (AGENTS.md, "Money"). The page then shows
    "Not specified" in the boxes these readings fill."""
    return os.environ.get("HIRING_RADAR_FACTS", "").strip().lower() == "off"


def read_pending(
    conn: sqlite3.Connection,
    *,
    job_ids: list[int] | None = None,
    limit: int | None = None,
    batch: bool = False,
    call_fn=None,
    batch_fn=None,
    model: str = DEFAULT_MODEL,
    log=print,
    wait_open_batches: bool = True,
) -> FactsReport:
    """Read every queued job (or the named ones). `batch=True` sends one Message Batch."""
    from app.pipeline import _input_sha256, close_batch, record_batch

    report = FactsReport(model=model)
    if switched_off():
        return report
    version = facts_version(model)
    in_flight: set[int] = set()
    if batch:
        batch_fn = batch_fn or default_batch_fn()
        in_flight = resume_open_batches(conn, batch_fn, model, log, report, wait_open_batches)
    rows = [
        r
        for r in pending_jobs(conn, version, job_ids=job_ids, limit=limit)
        if r["id"] not in in_flight
    ]
    if not rows:
        return report
    eur, _ = estimate_eur(conn, len(rows), model, batch)
    if eur > RUN_CAP_EUR:
        log(
            f"  facts: {len(rows)} jobs would cost about €{eur:.2f}, above the €{RUN_CAP_EUR:.0f} cap;"
            " nothing read. Run `python -m app read-facts --limit N` to read part of the queue."
        )
        report.skipped_over_cap = len(rows)
        return report
    requests = {
        str(r["id"]): build_request(
            r["title"],
            r["description_text"],
            ", ".join(_places_for(conn, r["id"], r["city"])) or None,
            model,
        )
        for r in rows
    }
    if batch:
        sent_hashes = {
            r["id"]: _input_sha256(extraction_input(r["title"], r["description_text"]))
            for r in rows
        }
        submitted: list[str] = []

        def on_submit(batch_id: str) -> None:
            record_batch(
                conn,
                batch_id,
                version,
                [r["id"] for r in rows],
                input_hashes=sent_hashes,
                kind="facts",
            )
            submitted.append(batch_id)

        log(f"  facts batch: submitting {len(rows)} reading{'' if len(rows) == 1 else 's'}")
        try:
            payload = [{"custom_id": k, "params": v} for k, v in requests.items()]
            results = (
                batch_fn(payload, on_submit=on_submit)
                if hasattr(batch_fn, "resume")
                else batch_fn(payload)
            )
        except Exception as e:  # the batch itself failed: every job stays queued
            if submitted:
                raise
            for r in rows:
                _apply(conn, r, e, version, model, report, batch, log)
            return report
        _apply_batch_results(
            conn, rows, results, version, model, report, log, expected_hashes=sent_hashes
        )
        for batch_id in submitted:
            close_batch(conn, batch_id, "applied")
        return report
    call_fn = call_fn or default_call_fn()
    for r in rows:
        try:
            outcome = call_fn(requests[str(r["id"])])
        except Exception as e:  # a failed call says nothing about the posting; retried next run
            outcome = e
        _apply(conn, r, outcome, version, model, report, batch, log)
    return report
