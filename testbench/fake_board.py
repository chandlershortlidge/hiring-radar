"""The fake job board: the bench's postings, served in each board system's own format.

Does: build, for every company board the cases name, the JSON that board system's public
API would return (Greenhouse, Ashby, Lever), and answer the three adapters' requests with
it. So a bench posting enters through the real adapter (`parse`), the real feed dispatch and
the real ingest, exactly as a posting from a real board does.
Does NOT: open a network connection. A request for any address that is not one of the
bench's boards raises: the bench never goes online.

A posting marked `closes` (testbench/cases.py) is on its board at the first collection and
gone at the second: `fetch_json_for(cases, collection=2)` leaves it out, as a real board
does once the employer takes the posting down. It is listed last, so it takes the last job
number and every other case keeps the number it had before it was added (HIR-1240).

Invariant: one feed per company board, in the shape of a config/feeds.json entry.
"""

import html

from app.sources import ashby, greenhouse, lever
from testbench.cases import Case

POSTED_AT = "2026-12-15T09:00:00Z"


class NotABenchBoard(RuntimeError):
    pass


def _paragraphs_html(text: str) -> str:
    return "".join(
        f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in text.split("\n\n") if p.strip()
    )


def _greenhouse(case: Case, posting_id: str) -> dict:
    return {
        "id": posting_id,
        "title": case.title,
        "absolute_url": f"https://boards.greenhouse.io/{case.token}/jobs/{posting_id}",
        "location": {"name": case.location},
        # Greenhouse sends HTML-escaped HTML.
        "content": html.escape(_paragraphs_html(case.text)),
        "first_published": POSTED_AT,
    }


def _ashby(case: Case, posting_id: str) -> dict:
    return {
        "id": posting_id,
        "title": case.title,
        "jobUrl": f"https://jobs.ashbyhq.com/{case.token}/{posting_id}",
        "location": case.location,
        "secondaryLocations": [],
        "workplaceType": "Remote" if case.remote else "OnSite",
        "descriptionPlain": case.text,
        "publishedAt": POSTED_AT,
    }


def _lever(case: Case, posting_id: str) -> dict:
    return {
        "id": posting_id,
        "text": case.title,
        "hostedUrl": f"https://jobs.lever.co/{case.token}/{posting_id}",
        "categories": {"location": case.location},
        "workplaceType": "remote" if case.remote else "on-site",
        "descriptionPlain": case.text,
        "createdAt": 1797325200000,
    }


_SHAPES = {"greenhouse": _greenhouse, "ashby": _ashby, "lever": _lever}
_URLS = {"greenhouse": greenhouse.board_url, "ashby": ashby.board_url, "lever": lever.board_url}


def _in_order(cases: list[Case]) -> list[Case]:
    """The cases in their own order, the ones that close moved to the end."""
    return sorted(cases, key=lambda c: c.closes)


def feeds(cases: list[Case]) -> list[dict]:
    """One config/feeds.json-shaped entry per company board, in first-seen order."""
    out: dict[str, dict] = {}
    for c in _in_order(cases):
        out.setdefault(c.board, {"type": c.system, "token": c.token, "company": c.company})
    return list(out.values())


def responses(cases: list[Case], collection: int = 1) -> dict[str, object]:
    """Board API address -> the JSON it answers with at the first or second collection."""
    jobs: dict[str, list] = {}
    for c in _in_order(cases):
        board = jobs.setdefault(c.board, [])  # a board stays up when its postings are gone
        if not (c.closes and collection > 1):
            board.append(_SHAPES[c.system](c, c.id))
    out = {}
    for board, items in jobs.items():
        system, token = board.split(":", 1)
        out[_URLS[system](token)] = items if system == "lever" else {"jobs": items}
    return out


def fetch_json_for(cases: list[Case], collection: int = 1):
    """A stand-in for app.sources.fetch_json that knows only the bench's boards, answering
    as they stand at that collection."""
    answers = responses(cases, collection)

    def fetch_json(url: str, headers: dict | None = None, timeout: int = 30):
        if url not in answers:
            raise NotABenchBoard(f"the bench never goes online; no fake board at {url}")
        return answers[url]

    return fetch_json
