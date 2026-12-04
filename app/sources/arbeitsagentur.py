"""Bundesagentur für Arbeit Jobsuche: https://rest.arbeitsagentur.de/jobboerse/jobsuche-service

Germany's federal job board. Free, no account: every request carries the public header
`X-API-Key: jobboerse-jobsuche`. Not an official public API — it is the access the
agency's own site uses (documented by the community at github.com/bundesAPI/jobsuche-api),
so it can change without notice.

Two calls per posting (shapes recorded from a live call, 2026-10-18):
- search `GET /pc/v6/jobs?was=..&wo=..&umkreis=..&veroeffentlichtseit=..&page=..&size=..`
  → `{"ergebnisliste": [...], "maxErgebnisse": int, "page": int, "size": int, "woOutput",
  "facetten"}`. A result carries `referenznummer`, `stellenangebotsTitel`, `firma`,
  `stellenlokationen` (`[{"adresse": {"ort": ..}}]`), `datumErsteVeroeffentlichung`,
  `externeURL`, `hauptberuf`, but no description. (The v4 search, `stellenangebote` with
  `refnr`, now answers `403 No match found for request`.)
- details `GET /pc/v4/jobdetails/{base64(refnr)}` → the same fields plus
  `stellenangebotsBeschreibung` (the description, Markdown-ish text).

tests/fixtures/feeds/arbeitsagentur_*.json are trimmed from that live call.

Postings from partner boards often have no description in the details response; those
are skipped (a Posting needs description text), the same as other adapters skip empties.

Pagination: page numbers start at 1; stop on an empty page or once page*size covers
maxErgebnisse.

Does NOT filter by city, and holds no filtering policy of its own: `fetch` takes an
optional `title_filter` predicate (poll.py passes ingest's `in_scope_title`) and applies
it to the search result's own title, so an out-of-scope posting costs no details call.
A result whose search entry carries no title is fetched, not dropped — only ingest,
which sees the details title too, decides that. Imports stay one-directional: the
caller passes the filter in; this module never imports ingest.
"""

import base64
import re
import urllib.parse
from collections.abc import Callable

from app.html_text import html_to_text
from app.sources import Posting, fetch_json

SOURCE = "arbeitsagentur"
BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
JOB_PAGE = "https://www.arbeitsagentur.de/jobsuche/jobdetail/"


def listings(payload: dict) -> list[dict]:
    """The results in a search page that carry a reference number, each with `refnr` set.
    v6 returns them under `ergebnisliste` with `referenznummer`; v4 used `stellenangebote`
    and `refnr`. Both are read."""
    payload = payload or {}
    out = []
    for l in payload.get("ergebnisliste") or payload.get("stellenangebote") or []:
        ref = l.get("refnr") or l.get("referenznummer")
        if ref:
            out.append({**l, "refnr": ref})
    return out


def listing_title(listing: dict) -> str | None:
    """The title a search result already carries, before any details call. v6 uses
    `stellenangebotsTitel`, v4 used `titel`; None when neither is set."""
    title = listing.get("stellenangebotsTitel") or listing.get("titel")
    return str(title).strip() or None if title else None


def wanted(listing: dict, title_filter: Callable[[str], bool] | None) -> bool:
    """Pure: whether this search result is worth a details call. Without a filter, or
    when the result carries no title to judge, the answer is yes."""
    if title_filter is None:
        return True
    title = listing_title(listing)
    return title is None or title_filter(title)


def has_next(payload: dict) -> bool:
    if not listings(payload):
        return False
    try:
        page, size, total = (
            int(payload["page"]),
            int(payload["size"]),
            int(payload["maxErgebnisse"]),
        )
    except (KeyError, TypeError, ValueError):
        return False
    return page * size < total


def _cities(locations) -> list[str]:
    """Every place name in a `stellenlokationen` list, in its order."""
    out = []
    for loc in locations or []:
        city = ((loc or {}).get("adresse") or {}).get("ort")
        if city:
            out.append(str(city).strip())
    return out


# "Standorte: Berlin, Düsseldorf, …" — the line a multi-city posting's text names its
# places on (HIR-518). The places are on the label's line, or on the next non-empty line.
_STANDORTE = re.compile(r"^\W*standort(?:e|\(e\))?\W*:[ \t*_]*(.*)$", re.IGNORECASE | re.MULTILINE)
_STANDORTE_MAX = 300  # longer than any list of cities; a sentence is not a list


def standorte(text: str | None) -> list[str]:
    """The places a "Standorte:" line in the posting text lists, split on commas, slashes,
    semicolons, "und" and "oder"; [] when there is no such line."""
    out: list[str] = []
    for m in _STANDORTE.finditer(text or ""):
        line = m.group(1).strip()
        if not line:
            rest = text[m.end() :].lstrip("\n")
            line = next((l.strip() for l in rest.splitlines() if l.strip()), "")
        line = line.strip("*_ ")
        if not line or len(line) > _STANDORTE_MAX:
            continue
        out += [w.strip("*_-•· .") for w in re.split(r"[,;/|•]|\s+(?:und|oder|or|and)\s+", line)]
    return [w for w in out if w]


def places(listing: dict, details: dict, text: str | None = None) -> str | None:
    """Every place the posting names, as one location string ("Berlin; Hamburg; …"), or None.

    The search result's places come first: a posting listed in several cities is returned
    by a Berlin search with Berlin first, while its details may list another city first
    (seen live: Berlin in search, Leipzig first in details). The details' places and the
    text's "Standorte:" line follow, so a job open in nine cities counts in each tracked
    one (HIR-518); before, only the first place was kept."""
    names = (
        _cities(listing.get("stellenlokationen"))
        + [n for n in [(listing.get("arbeitsort") or {}).get("ort")] if n]
        + _cities(details.get("stellenlokationen"))
        + standorte(text)
    )
    seen, out = set(), []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return "; ".join(out) or None


def parse(listing: dict, details: dict) -> Posting | None:
    """One search result plus its details → a Posting, or None when there is no description.
    The location is every place the posting names (`places`)."""
    text = html_to_text(details.get("stellenangebotsBeschreibung") or "")
    title = (
        listing.get("stellenangebotsTitel")
        or details.get("stellenangebotsTitel")
        or listing.get("titel")
    )
    if not text or not title:
        return None
    location = places(listing, details, text)
    refnr = listing["refnr"]
    return Posting(
        source=SOURCE,
        source_job_id=refnr,
        url=JOB_PAGE + refnr,
        company=listing.get("firma") or details.get("firma") or listing.get("arbeitgeber"),
        title=str(title).strip(),
        location_raw=location,
        description_text=text,
        posted_at=(
            listing.get("datumErsteVeroeffentlichung")
            or details.get("datumErsteVeroeffentlichung")
            or listing.get("aktuelleVeroeffentlichungsdatum")
        ),
    )


def search_url(
    search: str, where: str | None, radius_km: int | None, days: int | None, page: int, size: int
) -> str:
    params = {"was": search, "angebotsart": 1, "page": page, "size": size}
    if where:
        params["wo"] = where
    if radius_km is not None:
        params["umkreis"] = radius_km
    if days is not None:
        params["veroeffentlichtseit"] = days
    return f"{BASE}/pc/v6/jobs?{urllib.parse.urlencode(params)}"


def details_url(refnr: str) -> str:
    return f"{BASE}/pc/v4/jobdetails/{base64.b64encode(refnr.encode()).decode()}"


def fetch(
    search: str,
    where: str | None = "Berlin",
    radius_km: int | None = 25,
    days: int | None = 30,
    max_pages: int = 2,
    size: int = 50,
    title_filter: Callable[[str], bool] | None = None,
) -> list[Posting]:
    out, page = [], 1
    while page <= max_pages:
        payload = fetch_json(
            search_url(search, where, radius_km, days, page, size), headers=HEADERS
        )
        for l in listings(payload):
            if not wanted(l, title_filter):
                continue
            p = parse(l, fetch_json(details_url(l["refnr"]), headers=HEADERS))
            if p:
                out.append(p)
        if not has_next(payload):
            break
        page += 1
    return out
