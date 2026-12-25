"""discover-boards: find company job boards we don't poll yet, from web search results.

Board feeds (Greenhouse, Lever, Ashby, JOIN) cover one company each, and none of those
services lists the companies using it. The search feeds never link to company ATS pages
(DECISIONS 2026-10-19), so the only way to find a new board is a page that mentions it.

Does:
  - build one `site:<address> <query>` search per (board address × query): the addresses
    are the board systems' in the source registry, the queries are config/discover.json's
    (for a launch, only the ones that name the launched city, HIR-363);
  - harvest result URLs into distinct (source, token) boards via check.parse_ats_url,
    counting the URLs that are not a board job page;
  - drop boards already in config/feeds.json (enabled or not) or in
    config/boards_rejected.json;
  - fetch each remaining board live and keep the postings the collector would keep
    (`ingest.screen`: its checks, in its order), or those in one named city for a launch;
  - append a board to feeds.json (`add_board`) or boards_rejected.json (`reject_board`)
    when the person says so;
  - or, launching a city (`--launch <city>`, HIR-132), apply Chandler's written board
    policy itself and add what passes: 5+ roles in that city, employers only, the rest
    left unrecorded, and two spending caps that stop the launch instead of adding.

Does NOT: ingest postings, call a model, or page through search results. A search hit is
only a lead. The board is checked live before it is reported, because indexed postings go
stale (cortea, 2026-10-19).

A launch is the one path that writes without being asked, and only within the policy
above (DECISIONS 2026-11-03, HIR-132, which supersedes the 2026-10-19 manual-approval
rule). Everywhere else approval is still manual, and rejecting stays manual always —
a rejection hides a board from every future search.

Invariants: `search_queries`, `harvest`, `new_boards`, `relevant_roles`, `feeds_entry`,
`agency_word`, `estimate_extraction_cost_eur`, `launch_decisions` and `launch_caps` are
pure. `agency_word` is this module's view of one shared rule: the word list it matches
lives in app/ingest.py, which applies it to postings from the country-wide sources too
(HIR-220), so changing the list changes both screens at once — on purpose. `run` does network I/O only through the injected `search` and `fetch_board`, so
tests never touch the network. A failed board fetch is reported and the run goes on, and
is never added — an empty role list from a dead board must not read as "too few roles".
A query with no results is reported, not skipped silently. A cap breach adds nothing at
all, rather than adding boards up to the limit: a half-launched city is worse than none.
"""

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from app import reread_cost, scope
from app.check import default_fetch_board, parse_ats_url
from app.extract import DEFAULT_MODEL
from app import ingest
from app.geo import REMOTE_EU, active_place
from app.ingest import AGENCY_WORDS, agency_name_word  # noqa: F401 (re-export, tested)
from app.poll import FEEDS_PATH
from app.sources import registry

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "discover.json"
REJECTED_PATH = ROOT / "config" / "boards_rejected.json"

Board = tuple[str, str]  # (source, token), e.g. ("greenhouse", "intercom")
BOARD_SOURCES = registry.BOARD_SOURCES


def names_city(query: str, city: str) -> bool:
    """Does the query name the place, as a whole word or phrase ("San Jose", not "Jose")?

    For "Remote (EU)" (a region rather than a city name), matches a query that names
    "remote" together with "Europe", "EU", or "EMEA" (or literally "Remote (EU)")."""
    if not city.strip():
        return False
    if city.casefold() == REMOTE_EU.casefold():
        if re.search(rf"(?<!\w){re.escape(city)}(?!\w)", query, re.IGNORECASE):
            return True
        return (
            re.search(r"(?<!\w)remote(?!\w)", query, re.IGNORECASE) is not None
            and re.search(r"(?<!\w)(?:europe|eu|emea)(?!\w)", query, re.IGNORECASE) is not None
        )
    return re.search(rf"(?<!\w){re.escape(city)}(?!\w)", query, re.IGNORECASE) is not None


def city_queries(config: dict, city: str | None = None) -> list[str]:
    """The settings file's queries; with `city`, only those that name it (HIR-363).

    A launch adds a board only for its roles in the launched city, so another city's
    query cannot find a board the launch adds: it would only spend Brave searches."""
    return [q for q in config["queries"] if city is None or names_city(q, city)]


def search_queries(config: dict, city: str | None = None) -> list[str]:
    queries = city_queries(config, city)
    if city is not None and not queries:
        raise ValueError(
            f"no queries in config/discover.json match {city!r}; add them before launching"
        )
    return [f"site:{d} {q}" for d in registry.BOARD_SEARCH_SITES for q in queries]


def harvest(urls: list[str]) -> tuple[list[Board], int]:
    """Result URLs → (distinct boards in first-seen order, URLs that name no board)."""
    boards, unparsed = {}, 0
    for url in urls:
        ref = parse_ats_url(url)
        if ref is None or ref.token is None:
            unparsed += 1
        else:
            boards.setdefault((ref.source, ref.token.lower()), None)
    return list(boards), unparsed


def known_boards(feeds_doc: dict) -> set[Board]:
    """Every board in feeds.json, disabled ones included."""
    return {(f["type"], f["token"].lower()) for f in feeds_doc.get("feeds", []) if f.get("token")}


def rejected_boards(rejected_doc: dict) -> set[Board]:
    return {(b["source"], b["token"].lower()) for b in rejected_doc.get("boards", [])}


def new_boards(found: list[Board], known: set[Board], rejected: set[Board]) -> list[Board]:
    return [b for b in found if b not in known and b not in rejected]


# The company a board's postings are collected under is the one in the board's entry in
# config/feeds.json, never the posting's own: every board adapter puts the entry's name
# first, `feeds_entry` always fills it, and Lever and Ashby postings carry no name at all.
# So the collector's company check is asked about that name. A caller that knows it passes
# it; one that does not gets this stand-in, which passes the check as a real entry's name
# does, so a whole board is never refused for a name its postings were not going to supply.
NAMED_BY_ITS_ENTRY = "named by its feeds.json entry"


def relevant_roles(postings, city: str | None = None, company: str | None = None) -> list[str]:
    """Titles (with city) of the postings the collector would keep: `ingest.screen`, the
    collector's own answer, never a copy of its checks kept here (HIR-427).

    With `city`, only roles in that one city count — what a launch needs, because a board
    full of Berlin roles is not evidence that it hires in New York. `company` is the name
    the board's feeds.json entry carries or would carry, which is the name its postings
    are collected under (see NAMED_BY_ITS_ENTRY).

    A role on a track set not to find boards (app/scope.py `finds_boards`) is collected
    from the boards we poll but never counted here, so no board is added for it (HIR-397).
    """
    out = []
    for p in postings:
        asked = replace(p, company=company or NAMED_BY_ITS_ENTRY)
        place = active_place(p.location_raw, p.title, p.description_text, p.url)
        track = scope.TRACKS.get(ingest.family_of(p.title))
        if track is None or not track.finds_boards:
            continue
        if ingest.screen(asked) is None and place and (city is None or place == city):
            out.append(f"{p.title} ({place})")
    return out


def feeds_entry(board: Board, company: str | None = None) -> dict:
    source, token = board
    return {"type": source, "enabled": True, "token": token, "company": company or token}


def parse_board(text: str) -> Board:
    source, sep, token = text.partition(":")
    if not sep or not source or not token:
        raise ValueError(f"expected source:token (e.g. greenhouse:intercom), got {text!r}")
    if source not in BOARD_SOURCES:
        raise ValueError(f"{source!r} is not a board source; one of {', '.join(BOARD_SOURCES)}")
    return source, token.lower()


@dataclass
class Candidate:
    board: Board
    total: int = 0
    relevant: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class Report:
    queries: list[tuple[str, int]] = field(default_factory=list)  # (query, result count)
    urls: int = 0
    unparsed: int = 0
    found: int = 0
    known: int = 0
    rejected: int = 0
    candidates: list[Candidate] = field(default_factory=list)


def run(
    config: dict,
    feeds_doc: dict,
    rejected_doc: dict,
    search,
    fetch_board=default_fetch_board,
    city: str | None = None,
) -> Report:
    """search(query) -> list[url]; fetch_board(source, token) -> list[Posting].

    With `city`, only the queries naming that city are searched (HIR-363), and a
    candidate's relevant roles are counted in that city only — what a launch judges
    boards on.
    """
    r = Report()
    urls = []
    for q in search_queries(config, city):
        hits = search(q)
        r.queries.append((q, len(hits)))
        urls += hits
    r.urls = len(urls)
    found, r.unparsed = harvest(urls)
    known, rejected = known_boards(feeds_doc), rejected_boards(rejected_doc)
    r.found = len(found)
    r.known = sum(b in known for b in found)
    r.rejected = sum(b in rejected and b not in known for b in found)
    for board in new_boards(found, known, rejected):
        c = Candidate(board)
        try:
            postings = fetch_board(*board)
            c.total, c.relevant = len(postings), relevant_roles(postings, city, company=board[1])
        except Exception as e:  # one dead board must not stop the run
            c.error = f"{type(e).__name__}: {str(e)[:160]}"
        r.candidates.append(c)
    return r


def report_lines(r: Report) -> list[str]:
    lines = [
        f"search: {q} → {n} results" if n else f"search: {q} → 0 results (check the query)"
        for q, n in r.queries
    ]
    lines.append(
        f"{len(r.queries)} Brave searches; {r.urls} URLs → {r.found} boards "
        f"({r.unparsed} URLs were not a board job page); "
        f"{r.known} already in feeds.json, {r.rejected} rejected before"
    )
    relevant = [c for c in r.candidates if c.relevant and not c.error]
    nothing = [c for c in r.candidates if not c.relevant and not c.error]
    failed = [c for c in r.candidates if c.error]
    lines.append(f"new boards with relevant roles: {len(relevant)}")
    for c in relevant:
        lines.append(
            f"  {c.board[0]}:{c.board[1]}: {c.total} jobs, {len(c.relevant)} relevant: "
            + "; ".join(c.relevant)
        )
        lines.append(f"    feeds.json: {json.dumps(feeds_entry(c.board))}")
    lines.append(f"nothing relevant now: {len(nothing)}")
    for c in nothing:
        lines.append(f"  {c.board[0]}:{c.board[1]}: {c.total} jobs, 0 relevant")
    if failed:
        lines.append(f"board fetch FAILED: {len(failed)}")
        for c in failed:
            lines.append(f"  {c.board[0]}:{c.board[1]}: {c.error}")
    return lines


# --- launching a city: the written policy, applied without asking (HIR-132) ------------
#
# Chandler's SF choices (HIR-123) turned into code. Every threshold here is his, written on
# the HIR-132 ticket; none of it is this module's judgment to re-tune.

MIN_ROLES_TO_ADD = 5  # "add every board with 5 or more roles that pass the filters"
MAX_LAUNCH_COST_EUR = 10.0  # stop and report rather than add, above this
MAX_DAILY_POSTINGS = 5000  # ...or above this many postings added to the daily download

# What one reading costs. Since HIR-225 the launch prices a reading from what readings have
# actually cost — `python -m app reread-cost`'s figure, the one the launch's first collection
# checks its own cap against (app/launch_read.py) — and the €10 cap above is unchanged
# (decided 14 Nov on HIR-225: measured price, same limit). The hand-made guess below is the
# fallback when the database holds too few readings to average: one extraction call,
# measured against app/extract.py by hand, rounded up and ignoring the prompt cache, so it
# errs towards stopping a launch too early. The prices live in app/reread_cost.py, the one
# place they are written down (HIR-221).
EXTRACT_INPUT_TOKENS = reread_cost.ESTIMATE_INPUT_TOKENS
EXTRACT_OUTPUT_TOKENS = reread_cost.ESTIMATE_OUTPUT_TOKENS
EUR_PER_USD = reread_cost.EUR_PER_USD
USD_PER_MTOK_IN, USD_PER_MTOK_OUT = reread_cost.MODEL_PRICES_USD_PER_MTOK[DEFAULT_MODEL][:2]


# The screen for "recruitment agency or job aggregator", which the policy skips. The word
# list and the match live in app/ingest.py beside the title filter, because the same rule
# now also decides whether a country-wide source's posting is stored (DECISIONS 2026-11-09,
# HIR-220); `AGENCY_WORDS` is re-exported here so this module stays the one place the board
# policy is read from. Behaviour is unchanged: the board token and the company name are
# matched together, and every verdict is reported, so the screen stays auditable.
def agency_word(board: Board, company: str | None = None) -> str | None:
    """The agency/aggregator word this board's name matches, or None. Pure."""
    return agency_name_word(board[1], company)


def estimate_extraction_cost_eur(n_postings: int) -> float:
    """What reading `n_postings` once with the current extractor costs, in euros. Pure."""
    usd = n_postings * (
        EXTRACT_INPUT_TOKENS / 1e6 * USD_PER_MTOK_IN
        + EXTRACT_OUTPUT_TOKENS / 1e6 * USD_PER_MTOK_OUT
    )
    return usd * EUR_PER_USD


@dataclass
class LaunchDecision:
    board: Board
    verdict: str  # "add" | "skip-agency" | "too-few-roles" | "failed"
    why: str
    roles: list[str] = field(default_factory=list)
    total: int = 0


def launch_decisions(
    candidates: list[Candidate],
    min_roles: int = MIN_ROLES_TO_ADD,
) -> list[LaunchDecision]:
    """The policy, applied to each candidate. Pure; the order of the checks is the policy's.

    A board that failed to fetch is reported, never added — an empty role list from a dead
    board must not read as "too few roles".
    """
    out = []
    for c in candidates:
        n = len(c.relevant)
        if c.error:
            out.append(LaunchDecision(c.board, "failed", c.error, c.relevant, c.total))
        elif w := agency_word(c.board):
            out.append(
                LaunchDecision(c.board, "skip-agency", f"name contains {w!r}", c.relevant, c.total)
            )
        elif n >= min_roles:
            out.append(
                LaunchDecision(c.board, "add", f"{n} roles in the city", c.relevant, c.total)
            )
        else:
            out.append(
                LaunchDecision(
                    c.board,
                    "too-few-roles",
                    f"{n} roles, under the {min_roles} needed; left unrecorded",
                    c.relevant,
                    c.total,
                )
            )
    return out


def launch_caps(
    decisions: list[LaunchDecision], eur_per_reading: float | None = None
) -> tuple[float, int, str | None]:
    """(cost in euros, postings added to the daily download, breach reason or None). Pure.

    The cost is of reading the roles that would actually be stored; the daily figure is
    every posting on the added boards, because a poll downloads a whole board.
    `eur_per_reading` is the measured price of one reading (HIR-225); without it the
    hand-made guess prices them.
    """
    adds = [d for d in decisions if d.verdict == "add"]
    to_read = sum(len(d.roles) for d in adds)
    daily = sum(d.total for d in adds)
    if eur_per_reading is None:
        cost = estimate_extraction_cost_eur(to_read)
    else:
        cost = to_read * eur_per_reading
    breach = None
    if cost > MAX_LAUNCH_COST_EUR:
        breach = (
            f"reading {to_read} new postings would cost about €{cost:.2f}, "
            f"over the €{MAX_LAUNCH_COST_EUR:.0f} cap"
        )
    elif daily > MAX_DAILY_POSTINGS:
        breach = (
            f"the {len(adds)} boards carry {daily} postings to download daily, "
            f"over the {MAX_DAILY_POSTINGS} cap"
        )
    return cost, daily, breach


def launch_report_lines(
    city: str,
    decisions: list[LaunchDecision],
    cost: float,
    daily: int,
    breach: str | None,
    applied: bool,
    measured_readings: int = 0,
) -> list[str]:
    """The launch's report. `measured_readings` is how many paid readings priced the cost
    (HIR-225); 0 means the hand-made guess did."""
    by = lambda v: [d for d in decisions if d.verdict == v]  # noqa: E731
    lines = [f"launch {city}: {len(decisions)} new boards judged"]
    for verdict, heading in (
        ("add", "added"),
        ("skip-agency", "skipped (agency/aggregator)"),
        ("too-few-roles", "left unrecorded"),
        ("failed", "FAILED to fetch"),
    ):
        ds = by(verdict)
        if not ds:
            continue
        lines.append(f"{heading}: {len(ds)}")
        for d in ds:
            lines.append(
                f"  {d.board[0]}:{d.board[1]}: {d.why}"
                + (f" — {'; '.join(d.roles[:6])}" if d.roles else "")
            )
    lines.append(
        f"one-time model reading: about €{cost:.2f} (cap €{MAX_LAUNCH_COST_EUR:.0f}); "
        f"{daily} postings added to the daily download (cap {MAX_DAILY_POSTINGS})"
    )
    lines.append(
        f"reading priced from the last {measured_readings} readings we paid for"
        if measured_readings
        else "reading priced from a rough guess: too few paid readings on record to average"
    )
    if breach:
        lines.append(f"STOPPED, nothing added: {breach}")
    elif not applied:
        lines.append("dry run: nothing written")
    else:
        lines.append(f"{len(by('add'))} boards written to config/feeds.json")
        if by("add"):
            lines.append(
                "first collection, reading only this city's new jobs (HIR-380): "
                + first_collection_command(city, by("add"))
            )
    return lines


def first_collection_command(city: str, adds: list[LaunchDecision]) -> str:
    """The poll that collects the added boards and reads only `city`'s new jobs. Pure.

    A plain poll would also read every older job waiting in this copy of the database,
    which the server reads for itself (HIR-380)."""
    only = " ".join(f"--only {d.board[0]}:{d.board[1]}" for d in adds)
    return f'uv run python -m app poll --launch "{city}" {only}'


# --- approval: the only writes ---------------------------------------------------------


def add_board(board: Board, path: Path = FEEDS_PATH, company: str | None = None) -> bool:
    """Append the board to feeds.json, one object per line like the rest. False if present."""
    doc = json.loads(path.read_text())
    if board in known_boards(doc):
        return False
    doc["feeds"].append(feeds_entry(board, company))
    _write_one_per_line(path, doc, "feeds")
    return True


def reject_board(board: Board, reason: str, today: str, path: Path = REJECTED_PATH) -> bool:
    """Append to boards_rejected.json. False if it is already there."""
    doc = json.loads(path.read_text())
    if board in rejected_boards(doc):
        return False
    doc["boards"].append({"source": board[0], "token": board[1], "reason": reason, "date": today})
    _write_one_per_line(path, doc, "boards")
    return True


def _write_one_per_line(path: Path, doc: dict, key: str) -> None:
    head = {k: v for k, v in doc.items() if k != key}
    parts = [f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in head.items()]
    items = ",\n".join(f"    {json.dumps(x, ensure_ascii=False)}" for x in doc[key])
    parts.append(f"  {json.dumps(key)}: [\n{items}\n  ]" if items else f"  {json.dumps(key)}: []")
    path.write_text("{\n" + ",\n".join(parts) + "\n}\n")
