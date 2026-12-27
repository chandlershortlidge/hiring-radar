"""The daily posting-link check closes jobs whose posting is gone (HIR-739)."""

import pytest

from app import db, posting_check as pc, queries as q
from app.posting_check import Page

NOW = "2026-12-12T08:00:00Z"
STEPSTONE = (
    "https://www.stepstone.de/stellenangebote--AI-Engineer-Agentic-Autonomous-Operations"
    "-m-f-x-Berlin-xHeron-Solutions-GmbH--14508323-inline.html"
)


def ago(days: float) -> str:
    return pc._hours_ago(NOW, days * 24)


def job(conn, company, source, url, first_days, last_days, sid=None):
    """A job with one sighting: first seen `first_days` ago, last seen `last_days` ago."""
    cur = conn.execute(
        "INSERT INTO job (company, title, description_text, first_seen, last_seen)"
        " VALUES (?, 'AI Engineer', 'jd', ?, ?)",
        (company, ago(first_days), ago(last_days)),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (cur.lastrowid, source, sid or f"{company}-{source}", url, ago(first_days), ago(last_days)),
    )
    conn.commit()
    return cur.lastrowid


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def status(conn, job_id, now=NOW):
    return q.job_detail(conn, job_id, now, include_incubating=True)["status"]


def open_ids(conn, now=NOW):
    rule, params = q.open_clause(now)
    return {r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {rule}", params)}


class Pages:
    """A fake web: link -> Page (or an exception to raise). Records every visit."""

    def __init__(self, pages):
        self.pages, self.visits = pages, []

    def __call__(self, url):
        self.visits.append(url)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page


def check(conn, pages, now=NOW):
    return pc.run(
        conn, now, fetcher=Pages(pages) if isinstance(pages, dict) else pages, pause=lambda s: None
    )


# --- the ticket's four cases ------------------------------------------------------------


def test_a_job_whose_link_returns_a_missing_page_is_closed(conn):
    j = job(conn, "Gone", "jsearch", "https://jobs.example.com/1", 20, 3)
    assert status(conn, j) == "open"
    result = check(conn, {"https://jobs.example.com/1": Page(404)})
    assert status(conn, j) == "closed" and j not in open_ids(conn)
    assert result.closed() == 1


def test_a_job_whose_stepstone_page_says_no_longer_available_is_closed(conn):
    """Job 912: StepStone answers 200 with a normal page that says the posting is over."""
    j = job(conn, "xHeron Solutions", "jsearch", STEPSTONE, 32, 7)
    page = "<html><h1>Oops!</h1><p>This job posting is no longer available.</p></html>"
    result = check(conn, {STEPSTONE: Page(200, page)})
    assert status(conn, j) == "closed" and j not in open_ids(conn)
    row = conn.execute(
        "SELECT outcome, detail, dead_at FROM posting_check WHERE job_id=?", (j,)
    ).fetchone()
    assert (row["outcome"], row["dead_at"]) == ("ended", NOW)
    assert result.by_site["stepstone.de"]["ended"] == 1


def test_a_job_whose_page_loads_normally_stays_open(conn):
    j = job(conn, "Alive", "jsearch", STEPSTONE, 20, 3)
    check(conn, {STEPSTONE: Page(200, "<h1>AI Engineer</h1><p>Apply now</p>")})
    assert status(conn, j) == "open" and j in open_ids(conn)
    assert (
        conn.execute("SELECT outcome FROM posting_check WHERE job_id=?", (j,)).fetchone()[0]
        == "live"
    )


def test_a_job_its_board_stopped_listing_over_the_limit_is_closed_without_a_visit(conn):
    """Check 1: a company-board job not listed for more than FEED_OPEN_DAYS is closed by the
    open rule itself, and the link check does not visit closed jobs."""
    stale = job(
        conn,
        "Stale",
        "greenhouse",
        "https://boards.greenhouse.io/x/jobs/1",
        20,
        q.FEED_OPEN_DAYS + 0.1,
    )
    fresh = job(
        conn,
        "Fresh",
        "greenhouse",
        "https://boards.greenhouse.io/x/jobs/2",
        20,
        q.FEED_OPEN_DAYS - 0.1,
    )
    assert (status(conn, stale), status(conn, fresh)) == ("closed", "open")
    pages = Pages({"https://boards.greenhouse.io/x/jobs/2": Page(200, "ok")})
    check(conn, pages)
    assert pages.visits == ["https://boards.greenhouse.io/x/jobs/2"]


# --- which jobs are visited -------------------------------------------------------------


def test_only_open_jobs_first_seen_over_7_days_ago_are_visited_once_a_day(conn):
    young = job(conn, "Young", "jsearch", "https://a.example/1", 6, 1)
    old = job(conn, "Old", "jsearch", "https://a.example/2", 8, 1)
    closed = job(conn, "Closed", "jsearch", "https://a.example/3", 60, 40)
    pages = Pages({"https://a.example/2": Page(200, "ok")})
    check(conn, pages)
    assert pages.visits == ["https://a.example/2"]
    # Again an hour later: checked within the day, so not visited again.
    check(conn, pages, now=pc._hours_ago(NOW, -1))
    assert pages.visits == ["https://a.example/2"]
    # The next morning it is due again.
    check(conn, pages, now=pc._hours_ago(NOW, -24))
    assert pages.visits == ["https://a.example/2"] * 2
    assert {young, closed}.isdisjoint(
        {r[0] for r in conn.execute("SELECT job_id FROM posting_check")}
    ) and old


def test_the_link_visited_is_the_one_the_apply_button_uses(conn):
    """The job list's Apply button and the check use one link (`apply_url`): with two search
    sightings last seen together, the earliest one."""
    j = job(conn, "Two", "jsearch", "https://first.example/1", 20, 1)
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'arbeitsagentur', 'aa-1', 'https://later.example/1', ?, ?)",
        (j, ago(10), ago(1)),
    )
    conn.commit()
    pages = Pages({"https://first.example/1": Page(200, "ok")})
    check(conn, pages)
    assert pages.visits == ["https://first.example/1"]


# --- what never closes a job ------------------------------------------------------------


@pytest.mark.parametrize(
    "answer, outcome",
    [
        (Page(403), "refused"),
        (Page(429), "refused"),
        (Page(500), "unclear"),
        (TimeoutError("slow"), "unclear"),
    ],
)
def test_a_refusal_an_error_or_a_timeout_never_closes_a_job(conn, answer, outcome):
    j = job(conn, "Maybe", "jsearch", "https://a.example/1", 20, 1)
    check(conn, {"https://a.example/1": answer})
    assert status(conn, j) == "open"
    assert (
        conn.execute("SELECT outcome FROM posting_check WHERE job_id=?", (j,)).fetchone()[0]
        == outcome
    )


def test_a_refusal_keeps_an_earlier_dead_verdict(conn):
    j = job(conn, "Dead", "jsearch", "https://a.example/1", 20, 1)
    check(conn, {"https://a.example/1": Page(410)})
    # Seen again by its source after the check: open again, and due the next morning.
    tomorrow = pc._hours_ago(NOW, -24)
    conn.execute("UPDATE job SET last_seen=? WHERE id=?", (pc._hours_ago(NOW, -1), j))
    conn.commit()
    assert status(conn, j, tomorrow) == "open"
    check(conn, {"https://a.example/1": Page(403)}, now=tomorrow)
    dead_at = conn.execute("SELECT dead_at FROM posting_check WHERE job_id=?", (j,)).fetchone()[0]
    assert dead_at == NOW  # the refusal did not clear it, nor set a new one


def test_a_site_that_refuses_three_visits_in_a_row_is_left_alone(conn):
    pages = {f"https://wall.example/{i}": Page(403) for i in range(5)}
    pages["https://open.example/1"] = Page(200, "ok")
    for i in range(5):
        job(conn, f"W{i}", "jsearch", f"https://wall.example/{i}", 20, 1)
    job(conn, "O", "jsearch", "https://open.example/1", 20, 1)
    fake = Pages(pages)
    result = check(conn, fake)
    assert [u for u in fake.visits if "wall" in u] == [
        f"https://wall.example/{i}" for i in range(3)
    ]
    assert "https://open.example/1" in fake.visits
    assert result.stopped == ["wall.example"] and result.by_site["wall.example"]["skipped"] == 2
    assert any("stopped visiting wall.example" in line for line in pc.report_lines(result))


def test_the_check_pauses_between_visits(conn):
    for i in range(3):
        job(conn, f"P{i}", "jsearch", f"https://a.example/{i}", 20, 1)
    pauses = []
    pc.run(
        conn,
        NOW,
        fetcher=Pages({f"https://a.example/{i}": Page(200) for i in range(3)}),
        pause=pauses.append,
    )
    assert pauses == [pc.PAUSE_S] * 2


# --- reopening --------------------------------------------------------------------------


def test_a_dead_job_its_source_lists_again_reopens_and_a_live_check_clears_it(conn):
    j = job(conn, "Back", "jsearch", "https://a.example/1", 20, 1)
    check(conn, {"https://a.example/1": Page(404)})
    assert status(conn, j) == "closed"
    later = pc._hours_ago(NOW, -24)
    conn.execute("UPDATE job SET last_seen=? WHERE id=?", (pc._hours_ago(NOW, -2), j))
    conn.commit()
    assert status(conn, j, later) == "open" and j in open_ids(conn, later)
    check(conn, {"https://a.example/1": Page(200, "ok")}, now=later)
    assert (
        conn.execute("SELECT dead_at FROM posting_check WHERE job_id=?", (j,)).fetchone()[0] is None
    )


# --- the open rule and its Python twin agree on dead links --------------------------------


def test_open_clause_and_status_agree_on_dead_links(conn):
    cases = {
        # name: (source, days since last seen, dead_at as days ago or None, expected)
        "never-checked": ("jsearch", 1, None, "open"),
        "dead-since-seen": ("jsearch", 1, 0.5, "closed"),
        "dead-at-last-sighting": ("jsearch", 1, 1, "closed"),
        "seen-after-dead": ("jsearch", 1, 1.5, "open"),
        "feed-fresh-but-dead": ("arbeitnow", 1, 0.5, "closed"),
    }
    ids = {}
    for name, (source, seen, dead, _) in cases.items():
        ids[name] = job(conn, name, source, f"https://a.example/{name}", 20, seen)
        if dead is not None:
            conn.execute(
                "INSERT INTO posting_check (job_id, url, checked_at, outcome, dead_at) VALUES (?, 'u', ?, 'gone', ?)",
                (ids[name], ago(dead), ago(dead)),
            )
    conn.commit()
    sql_open = open_ids(conn)
    for name, (_, _, _, expected) in cases.items():
        assert status(conn, ids[name]) == expected, name
        assert (ids[name] in sql_open) == (expected == "open"), name


# --- the verdict alone ------------------------------------------------------------------


def test_the_ended_wording_counts_only_on_its_own_site():
    words = "<p>This job posting is no longer available.</p>"
    assert pc.verdict(STEPSTONE, Page(200, words))[0] == "ended"
    assert pc.verdict("https://www.stepstone.at/x", Page(200, words.upper()))[0] == "ended"
    assert pc.verdict("https://blog.example.com/x", Page(200, words))[0] == "live"
    assert pc.verdict("https://x.example/1", Page(410))[0] == "gone"


# --- a job its own board lists is not closed by a dead copy's link (HIR-843) -------------

GREENHOUSE = "https://boards.greenhouse.io/xheron/jobs/77"
ENDED_PAGE = "<p>This job posting is no longer available.</p>"


def add_sighting(conn, job_id, source, url, first_days, last_days):
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (job_id, source, f"{job_id}-{source}", url, ago(first_days), ago(last_days)),
    )
    conn.execute(
        "UPDATE job SET last_seen = max(last_seen, ?) WHERE id = ?", (ago(last_days), job_id)
    )
    conn.commit()


def test_a_job_its_own_board_lists_today_is_not_closed_by_a_dead_copy_link(conn):
    """First seen as a StepStone copy, listed on its Greenhouse board two hours ago: the
    check leaves it alone, and its Apply link is the board's, not the dead copy."""
    j = job(conn, "xHeron", "jsearch", STEPSTONE, 30, 20)
    add_sighting(conn, j, "greenhouse", GREENHOUSE, 20, 2 / 24)
    pages = Pages({STEPSTONE: Page(200, ENDED_PAGE), GREENHOUSE: Page(200, "ok")})
    result = check(conn, pages)
    assert pages.visits == [] and result.closed() == 0
    assert status(conn, j) == "open" and j in open_ids(conn)
    assert q.job_detail(conn, j, NOW, include_incubating=True)["apply_url"] == GREENHOUSE
    listed = q.list_jobs(conn, q.Filters(), NOW, include_incubating=True)["jobs"]
    assert [x["apply_url"] for x in listed if x["id"] == j] == [GREENHOUSE]


def test_a_board_job_not_listed_in_its_latest_poll_is_checked_at_the_boards_link(conn):
    """Listed by its board a day and a half ago, not since: still open by the board's rule,
    so the check looks, and at the board's own link, never at the old copy."""
    j = job(conn, "Maybe", "jsearch", STEPSTONE, 30, 20)
    add_sighting(conn, j, "greenhouse", GREENHOUSE, 20, 1.5)
    pages = Pages({STEPSTONE: Page(200, ENDED_PAGE), GREENHOUSE: Page(404)})
    check(conn, pages)
    assert pages.visits == [GREENHOUSE]
    assert status(conn, j) == "closed"


def test_the_apply_link_prefers_a_board_then_the_latest_sighting_then_the_first():
    def s(source, url, first, last):
        return {"source": source, "url": url, "first_seen": first, "last_seen": last}

    old = s("jsearch", "https://old.example/1", "2026-11-01", "2026-11-20")
    recent = s("arbeitsagentur", "https://recent.example/1", "2026-11-10", "2026-12-11")
    board = s("greenhouse", GREENHOUSE, "2026-11-15", "2026-12-10")
    assert q.apply_url([old, recent, board]) == GREENHOUSE
    assert q.apply_url([old, recent]) == "https://recent.example/1"
    tie = s("arbeitsagentur", "https://tie.example/1", "2026-11-05", "2026-11-20")
    assert q.apply_url([tie, old]) == "https://old.example/1"
    assert q.apply_url([s("jsearch", None, "2026-11-01", "2026-11-02")]) is None
    assert q.apply_url([]) is None


def test_the_apply_link_ranks_kept_sightings_ahead_of_folded_copies():
    """HIR-1111: a link moved from a folded copy never outranks the kept job's own link
    within the same source tier, however recently it is re-sighted."""

    def s(source, url, first, last, folded=0):
        return {
            "source": source,
            "url": url,
            "first_seen": first,
            "last_seen": last,
            "folded": folded,
        }

    own = s("jsearch", "https://employer.example/1", "2026-11-10", "2026-11-20", folded=0)
    folded_newer = s("jsearch", "https://board.example/1", "2026-11-01", "2026-12-22", folded=1)
    assert q.apply_url([folded_newer, own]) == "https://employer.example/1"
    # A folded link is still used when the kept job has no URL of its own.
    no_url = s("paste", None, "2026-11-10", "2026-11-20", folded=0)
    assert q.apply_url([no_url, folded_newer]) == "https://board.example/1"
    # Complete feeds still outrank search sources, and own board outranks folded board.
    own_board = s("greenhouse", GREENHOUSE, "2026-11-15", "2026-12-01", folded=0)
    folded_board = s("lever", "https://jobs.lever.co/x/1", "2026-11-01", "2026-12-22", folded=1)
    assert q.apply_url([own, folded_board]) == "https://jobs.lever.co/x/1"
    assert q.apply_url([folded_board, own_board]) == GREENHOUSE


# --- a page whose site names a character set Python does not know (HIR-844) -------------


class _Response:
    """What urllib.request.urlopen hands back: a status, headers and a body."""

    def __init__(self, status, content_type, body):
        from email.message import Message

        self.status, self.headers, self._body = status, Message(), body
        self.headers["Content-Type"] = content_type

    def read(self, n=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize("charset", ["utf8mb4", "hex", "base64", "rot13", "zlib"])
def test_a_page_with_an_unknown_character_set_is_read_and_the_check_goes_on(
    conn, monkeypatch, charset
):
    """A site that sends a charset Python cannot decode text with ("utf8mb4", or a codec
    that is not a text encoding such as "hex") used to stop the whole run, every day,
    leaving that job and every job after it unchecked. Now the page is read as UTF-8."""
    ended = "<p>This job posting is no longer available. Bewerbung für Köln</p>"
    j1 = job(conn, "Odd charset", "jsearch", STEPSTONE, 20, 3)
    j2 = job(conn, "After it", "jsearch", "https://jobs.example.com/2", 20, 3, sid="b")
    answers = {
        STEPSTONE: _Response(200, f"text/html; charset={charset}", ended.encode("utf-8")),
        "https://jobs.example.com/2": _Response(200, "text/html", b"<h1>Apply now</h1>"),
    }
    monkeypatch.setattr(pc.urllib.request, "urlopen", lambda req, timeout: answers[req.full_url])

    assert "Köln" in pc.fetch(STEPSTONE).text

    pc.run(conn, NOW, pause=lambda s: None)
    outcomes = dict(conn.execute("SELECT job_id, outcome FROM posting_check").fetchall())
    assert outcomes == {j1: "ended", j2: "live"}


def test_hir_532_due_prefers_unflagged_link(conn):
    jid = job(conn, "Acme", "jsearch", "https://acme.example/ai-engineer", 20, 10)
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen, link_mismatch)"
        " VALUES (?, 'jsearch', 'bad', 'https://wrong.example/plastics', ?, ?, 1)",
        (jid, "2026-12-01T00:00:00Z", "2026-12-26T00:00:00Z"),
    )
    conn.commit()
    due = dict(pc.due(conn, NOW))
    assert due[jid] == "https://acme.example/ai-engineer"
