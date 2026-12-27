import json

import pytest

from app import db, pipeline, poll
from app.extract import EmptyExtractionError, Extraction, Mention, Proposed, extractor_version
from app.ingest import ingest_one
from app.sources import Posting
from app.taxonomy import Taxonomy

TAX = Taxonomy(
    {
        "version": 2,
        "skills": [{"id": "python", "display": "Python"}, {"id": "rag", "display": "RAG"}],
    }
)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    for i in range(3):
        ingest_one(
            conn=c,
            p=Posting(
                "arbeitnow",
                f"a{i}",
                "",
                f"Co{i}",
                "AI Engineer",
                "Berlin",
                f"Python and RAG job {i}",
            ),
        )
    return c


def fake_extract(mentions, proposed=()):
    def fn(text, tax, model):
        v = extractor_version(tax, model)
        return Extraction(
            mentions=list(mentions),
            proposed=list(proposed),
            extractor_version=v,
            taxonomy_version=tax.version,
        )

    return fn


def test_extract_pending_stores_mentions_and_stamps_jobs(conn):
    fn = fake_extract(
        [Mention("python", "required", "Python")], [Proposed("Rust", "required", "Rust")]
    )
    r = pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    assert (r.attempted, r.succeeded, r.mentions, r.proposed) == (3, 3, 3, 3)
    assert conn.execute("SELECT count(*) FROM skill_mention").fetchone()[0] == 3
    assert (
        conn.execute("SELECT count(*) FROM proposed_skill WHERE status='pending'").fetchone()[0]
        == 3
    )
    assert (
        conn.execute("SELECT count(*) FROM job WHERE extracted_version IS NULL").fetchone()[0] == 0
    )
    # Second run: nothing to do.
    assert pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None).attempted == 0


def test_extraction_stores_german_and_degree_on_the_job(conn):
    from app.extract import Degree, German

    def fn(text, tax, model):
        return Extraction(
            mentions=[],
            german=German("required", "inferred", None),
            degree=Degree("master", "required", True, "M.Sc."),
            extractor_version=extractor_version(tax, model),
            taxonomy_version=tax.version,
        )

    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    row = conn.execute(
        "SELECT german, german_basis, german_signal, degree, degree_requirement, degree_or_equivalent, degree_signal"
        " FROM job WHERE id=1"
    ).fetchone()
    assert tuple(row) == ("required", "inferred", None, "master", "required", 1, "M.Sc.")


def test_extraction_stores_production_on_the_job(conn):
    from app.extract import Production

    def fn(text, tax, model):
        return Extraction(
            mentions=[],
            production=Production("required", "stated", "shipped to production"),
            extractor_version=extractor_version(tax, model),
            taxonomy_version=tax.version,
        )

    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    row = conn.execute(
        "SELECT production, production_basis, production_signal FROM job WHERE id=1"
    ).fetchone()
    assert tuple(row) == ("required", "stated", "shipped to production")


def test_extraction_clears_production_when_not_asked_for(conn):
    """Re-extraction overwrites, so a job that loses the demand must go back to NULL."""
    conn.execute(
        "UPDATE job SET production='required', production_basis='stated', production_signal='x' WHERE id=1"
    )

    def fn(text, tax, model):
        return Extraction(
            mentions=[],
            extractor_version=extractor_version(tax, model),
            taxonomy_version=tax.version,
        )

    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    row = conn.execute(
        "SELECT production, production_basis, production_signal FROM job WHERE id=1"
    ).fetchone()
    assert tuple(row) == (None, None, None)


def test_legacy_stamped_jobs_are_never_re_extracted(conn):
    conn.execute("UPDATE job SET extracted_version='legacy' WHERE id=1")
    r = pipeline.extract_pending(
        conn, TAX, fake_extract([Mention("python", "required", "Python")]), "m", log=lambda *_: None
    )
    assert r.attempted == 2
    assert conn.execute("SELECT extracted_version FROM job WHERE id=1").fetchone()[0] == "legacy"


def test_a_rejected_label_is_not_re_queued(conn):
    fn = fake_extract(
        [], [Proposed("Search", "required", "search"), Proposed("Rust", "required", "Rust")]
    )
    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    conn.execute("UPDATE proposed_skill SET status='rejected' WHERE label='Search'")
    pipeline.extract_pending(
        conn, TAX, fn, "m2", log=lambda *_: None
    )  # new version: everything re-extracts
    pending = [
        r[0] for r in conn.execute("SELECT label FROM proposed_skill WHERE status='pending'")
    ]
    assert sorted(set(pending)) == ["Rust"] and len(pending) == 3


def test_zero_skill_job_is_stamped_and_not_retried(conn):
    r = pipeline.extract_pending(conn, TAX, fake_extract([]), "m", log=lambda *_: None)
    assert r.succeeded == 3 and r.mentions == 0
    assert (
        pipeline.extract_pending(conn, TAX, fake_extract([]), "m", log=lambda *_: None).attempted
        == 0
    )


def test_failed_job_stays_pending_and_others_proceed(conn):
    calls = {"n": 0}

    def flaky(text, tax, model):
        calls["n"] += 1
        if "job 1" in text:
            raise RuntimeError("boom")
        return fake_extract([Mention("rag", "required", "RAG")])(text, tax, model)

    r = pipeline.extract_pending(conn, TAX, flaky, "m", log=lambda *_: None)
    assert r.succeeded == 2 and [j for j, _ in r.failed] == [2]
    assert (
        conn.execute("SELECT count(*) FROM job WHERE extracted_version IS NULL").fetchone()[0] == 1
    )


def _blank(text, tax, model):
    raise EmptyExtractionError("tool call carried nothing")


def _blanks(conn, job_id):
    return conn.execute("SELECT blank_extractions FROM job WHERE id=?", (job_id,)).fetchone()[0]


def test_a_blank_read_is_counted_and_the_job_stays_for_one_more_try(conn):
    # HIR-172: try twice, then drop (Chandler's decision of 5 Nov). First read: counted only.
    r = pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None)
    assert (
        sorted(j for j, _ in r.failed) == [1, 2, 3] and r.dropped == []
    )  # queue order is newest first (HIR-193)
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    assert [_blanks(conn, i) for i in (1, 2, 3)] == [1, 1, 1]
    assert (
        conn.execute("SELECT count(*) FROM job WHERE extracted_version IS NULL").fetchone()[0] == 3
    )


def test_a_second_blank_read_drops_the_posting(conn):
    pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None)
    r = pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None)
    v = extractor_version(TAX, "m")
    assert r.dropped == []
    assert sorted(j for j, _ in r.marked_unreadable) == [
        1,
        2,
        3,
    ]  # queue order is newest first (HIR-193)
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    assert conn.execute("SELECT count(*) FROM job_source").fetchone()[0] == 3
    assert [
        tuple(row)
        for row in conn.execute("SELECT unreadable_version, blank_extractions FROM job ORDER BY id")
    ] == [(v, 0), (v, 0), (v, 0)]
    # Nothing is left to attempt for this version, so a third run is free.
    assert pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None).attempted == 0


def test_a_posting_that_reads_blank_once_then_fine_is_kept(conn):
    reads = {"n": 0}

    def blank_then_fine(text, tax, model):
        reads["n"] += 1
        if reads["n"] <= 3:
            raise EmptyExtractionError("tool call carried nothing")
        return fake_extract([Mention("python", "required", "Python")])(text, tax, model)

    pipeline.extract_pending(conn, TAX, blank_then_fine, "m", log=lambda *_: None)
    r = pipeline.extract_pending(conn, TAX, blank_then_fine, "m", log=lambda *_: None)
    assert r.succeeded == 3 and r.dropped == []
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    # HIR-199: the successful reading resets the count, so the blank before it no longer counts.
    assert [_blanks(conn, i) for i in (1, 2, 3)] == [0, 0, 0]


def test_a_blank_read_after_a_successful_one_does_not_drop_the_posting(conn):
    # HIR-199: the two blank reads that drop a posting must be consecutive. Blank, then a good
    # reading, then blank again must leave the job and its skills alone — only the version bump
    # between them put a readable posting back in the queue.
    reads = {"n": 0}

    def blank_then_fine_then_blank(text, tax, model):
        reads["n"] += 1
        if reads["n"] <= 3 or reads["n"] > 6:
            raise EmptyExtractionError("tool call carried nothing")
        return fake_extract([Mention("python", "required", "Python")])(text, tax, model)

    pipeline.extract_pending(conn, TAX, blank_then_fine_then_blank, "m", log=lambda *_: None)
    pipeline.extract_pending(conn, TAX, blank_then_fine_then_blank, "m", log=lambda *_: None)
    assert [_blanks(conn, i) for i in (1, 2, 3)] == [0, 0, 0]
    # A version bump re-reads the stamped jobs; this third reading is blank again.
    conn.execute("UPDATE job SET extracted_version='older'")
    conn.commit()
    r = pipeline.extract_pending(conn, TAX, blank_then_fine_then_blank, "m", log=lambda *_: None)
    assert r.dropped == [] and sorted(j for j, _ in r.failed) == [1, 2, 3]
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    assert conn.execute("SELECT count(*) FROM skill_mention").fetchone()[0] == 3  # skills kept
    assert [_blanks(conn, i) for i in (1, 2, 3)] == [1, 1, 1]


def test_an_ordinary_failure_is_never_counted_as_blank_or_dropped(conn):
    # A connection error says nothing about the posting, so it is retried for ever.
    def boom(text, tax, model):
        raise RuntimeError("boom")

    for _ in range(3):
        r = pipeline.extract_pending(conn, TAX, boom, "m", log=lambda *_: None)
    assert r.dropped == [] and len(r.failed) == 3
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    assert [_blanks(conn, i) for i in (1, 2, 3)] == [0, 0, 0]


def test_the_report_line_names_dropped_postings(conn):
    pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None)
    r = pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None)
    assert "failed=3 dropped=0 unreadable=3 reread_failed=0" in r.line()


def test_version_bump_requeues_everything(conn):
    fn = fake_extract([Mention("python", "required", "Python")])
    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    tax2 = Taxonomy({"version": 3, "skills": [{"id": "python", "display": "Python"}]})
    r = pipeline.extract_pending(conn, tax2, fn, "m", log=lambda *_: None)
    assert r.attempted == 3
    versions = {r[0] for r in conn.execute("SELECT DISTINCT extractor_version FROM skill_mention")}
    assert versions == {extractor_version(tax2, "m")}  # replaced, not accumulated
    assert conn.execute("SELECT count(*) FROM skill_mention").fetchone()[0] == 3


def test_never_extracted_jobs_come_before_re_reads_newest_first(conn):
    # Stamp jobs 1 and 3 with an old version; job 2 was never read. After a version bump the
    # queue holds all three, and the unread job must come first so a fresh posting never waits
    # behind a database-wide re-read (HIR-193). Within each group: newest first.
    conn.execute("UPDATE job SET extracted_version='x2-old' WHERE id IN (1, 3)")
    rows = pipeline.jobs_needing_extraction(conn, "x2-new")
    assert [r["id"] for r in rows] == [2, 3, 1]


def _close(conn, job_id):
    """Make a job closed under the dashboard's open rule: no sighting for years."""
    conn.execute("UPDATE job SET last_seen='2020-01-01T00:00:00Z' WHERE id=?", (job_id,))
    conn.execute("UPDATE job_source SET last_seen='2020-01-01T00:00:00Z' WHERE job_id=?", (job_id,))


def test_version_bump_requeues_only_open_jobs(conn):
    # All three jobs carry an old stamp; job 1 is closed. The bump re-reads only the open
    # two, and the closed job keeps its old skills and old version stamp (HIR-195).
    fn = fake_extract([Mention("python", "required", "Python")])
    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    old = extractor_version(TAX, "m")
    _close(conn, 1)
    tax2 = Taxonomy({"version": 3, "skills": [{"id": "python", "display": "Python"}]})
    assert [
        r["id"] for r in pipeline.jobs_needing_extraction(conn, extractor_version(tax2, "m"))
    ] == [3, 2]
    r = pipeline.extract_pending(conn, tax2, fn, "m", log=lambda *_: None)
    assert (r.attempted, r.reread_queued, r.skipped_closed) == (2, 2, 1)
    assert conn.execute("SELECT extracted_version FROM job WHERE id=1").fetchone()[0] == old
    assert (
        conn.execute("SELECT extractor_version FROM skill_mention WHERE job_id=1").fetchone()[0]
        == old
    )


def test_a_closed_job_never_read_still_gets_its_first_read(conn):
    # Only re-reads are limited to open jobs: a job with no extraction at all is read
    # whatever its status, or it would stay blank for ever.
    _close(conn, 2)
    assert [r["id"] for r in pipeline.jobs_needing_extraction(conn, "v1")] == [3, 2, 1]


NOW = "2026-11-27T12:00:00Z"


def _last_seen_days_ago(conn, job_id, days):
    """Make a job last sighted `days` before NOW (first sighted long before)."""
    from app.queries import _days_ago

    seen = _days_ago(NOW, days)
    conn.execute(
        "UPDATE job SET first_seen='2020-01-01T00:00:00Z', last_seen=? WHERE id=?", (seen, job_id)
    )
    conn.execute(
        "UPDATE job_source SET first_seen='2020-01-01T00:00:00Z', last_seen=? WHERE job_id=?",
        (seen, job_id),
    )


def test_a_version_bump_also_re_reads_jobs_closed_inside_the_rising_panels_periods(conn):
    # HIR-303: job 1 closed three weeks ago, inside the panel's last 8 weeks, so it is read
    # again with the open jobs; job 2 closed ten weeks ago and keeps its old reading.
    # Sighted by a company board, a complete source, so each closed 2 days after its last
    # sighting (Arbeitnow and Startup Jobs are sampled sources since HIR-787 and HIR-842,
    # and would keep it open 30).
    conn.execute("UPDATE job_source SET source='greenhouse'")
    conn.execute("UPDATE job SET extracted_version='x-old'")
    _last_seen_days_ago(conn, 1, 21)
    _last_seen_days_ago(conn, 2, 70)
    assert [r["id"] for r in pipeline.jobs_needing_extraction(conn, "x-new", now=NOW)] == [3, 1]
    assert pipeline.closed_reread_skips(conn, "x-new", now=NOW) == 1
    assert pipeline.reread_queue_size(conn, NOW) == 2


@pytest.mark.parametrize("days", [0, 2, 10, 27, 30, 55, 58, 59, 60, 61, 90, 400])
def test_the_re_read_takes_exactly_the_jobs_the_rising_panel_compares(conn, days):
    # The queue's window and the panel's two periods are one rule, so a job is re-read
    # after a version bump if and only if the panel counts it in either period (HIR-303).
    from app import queries

    conn.execute("DELETE FROM job WHERE id IN (2, 3)")
    # Long enough to be a posting the panel counts, not a fragment it leaves out.
    conn.execute(
        "UPDATE job SET extracted_version='x-old', description_text=?",
        ("Python and RAG job. " * (queries.THIN_CHARS // 10 + 1),),
    )
    _last_seen_days_ago(conn, 1, days)
    current_start = queries._days_ago(NOW, queries.RISING_DAYS)
    previous_start = queries._days_ago(NOW, 2 * queries.RISING_DAYS)
    counted = (
        queries._open_during(conn, queries.Filters(), previous_start, current_start)[0]
        + queries._open_during(conn, queries.Filters(), current_start, NOW)[0]
    )
    requeued = [r["id"] for r in pipeline.jobs_needing_extraction(conn, "x-new", now=NOW)]
    assert (requeued == [1]) == (counted > 0)


def test_a_reopened_repost_with_a_stale_stamp_is_requeued(conn):
    fn = fake_extract([Mention("python", "required", "Python")])
    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    _close(conn, 1)
    assert 1 not in [r["id"] for r in pipeline.jobs_needing_extraction(conn, "v-new")]
    # The poll sees the same posting again: ingest bumps last_seen, the job counts as open.
    ingest_one(
        conn=conn,
        p=Posting("arbeitnow", "a0", "", "Co0", "AI Engineer", "Berlin", "Python and RAG job 0"),
    )
    assert 1 in [r["id"] for r in pipeline.jobs_needing_extraction(conn, "v-new")]


def test_the_log_states_reread_and_closed_skip_counts(conn):
    fn = fake_extract([Mention("python", "required", "Python")])
    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    _close(conn, 3)
    lines = []
    tax2 = Taxonomy({"version": 3, "skills": [{"id": "python", "display": "Python"}]})
    pipeline.extract_pending(conn, tax2, fn, "m", log=lines.append)
    assert any(
        "2 jobs queued (open in the last 56 days)" in l and "1 older closed jobs skipped" in l
        for l in lines
    )


def test_extract_pending_processes_the_queue_in_that_order(conn):
    conn.execute("UPDATE job SET extracted_version='x2-old' WHERE id IN (1, 3)")
    seen = []

    def fn(text, tax, model):
        seen.append(text)
        return fake_extract([Mention("python", "required", "Python")])(text, tax, model)

    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    assert [t[-1] for t in seen] == ["1", "2", "0"]  # job text ends in its index: ids 2, 3, 1


def test_a_run_of_three_with_no_skills_at_all_is_flagged_all_blank(conn):
    fn = fake_extract([])  # succeeds, zero mentions, every time
    r = pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    assert (r.attempted, r.mentions) == (3, 0)
    assert r.all_blank


def test_a_small_or_partly_successful_run_is_not_all_blank(conn):
    fn = fake_extract([])
    r = pipeline.extract_pending(conn, TAX, fn, "m", limit=2, log=lambda *_: None)
    assert r.attempted == 2 and not r.all_blank  # below ALL_BLANK_MIN: could be sparse postings
    one = fake_extract([Mention("python", "required", "Python")])
    r2 = pipeline.extract_pending(conn, TAX, one, "m", log=lambda *_: None)
    assert r2.mentions > 0 and not r2.all_blank
    busy = pipeline.ExtractReport(skipped_busy=True)
    assert not busy.all_blank


def test_poll_feeds_continues_past_a_failing_feed(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    feeds = [{"type": "arbeitnow"}, {"type": "greenhouse", "token": "acme"}]
    good = [Posting("greenhouse", "1", "", "Acme", "AI Engineer", "Berlin", "Python please")]

    def fetch(feed):
        if feed["type"] == "arbeitnow":
            raise OSError("timeout")
        return good

    lines = []
    r = poll.poll_feeds(conn, feeds, fetch=fetch, log=lines.append)
    assert r.new == 1 and r.new_job_ids == [1]
    assert any("arbeitnow: FAILED OSError" in l for l in lines)


def test_poll_feeds_continues_past_a_feed_whose_ingest_crashes(tmp_path, monkeypatch):
    """HIR-838: a posting the code cannot read stops only its own feed, never the later ones."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    feeds = [{"type": "arbeitnow"}, {"type": "greenhouse", "token": "acme"}]
    bad = [Posting("arbeitnow", "x", "", "Bad", "AI Engineer", "Berlin", "Python please")]
    good = [Posting("greenhouse", "1", "", "Acme", "AI Engineer", "Berlin", "Python please")]
    real = poll.ingest

    def ingest(conn, postings):
        if postings is bad:
            raise RecursionError("maximum recursion depth exceeded")
        return real(conn, postings)

    monkeypatch.setattr(poll, "ingest", ingest)
    lines = []
    r = poll.poll_feeds(
        conn, feeds, fetch=lambda f: bad if f["type"] == "arbeitnow" else good, log=lines.append
    )
    assert r.new == 1
    assert any("arbeitnow: INGEST FAILED RecursionError" in l for l in lines)


def test_a_crash_while_storing_is_reported_and_its_run_recorded_as_failed(tmp_path, monkeypatch):
    """HIR-1084: the crash HIR-838 lets the poll carry past still reaches Sentry, and the
    feed's run says it failed, so the morning check sees it. The later feed is stored."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    feeds = [{"type": "greenhouse", "token": "acme"}, {"type": "arbeitnow"}]
    bad = [Posting("greenhouse", "x", "", "Acme", "AI Engineer", "Berlin", "Python please")]
    good = [Posting("arbeitnow", "1", "", "Later", "AI Engineer", "Berlin", "Python please")]
    real = poll.ingest

    def ingest(conn, postings):
        if postings is bad:
            raise RecursionError("maximum recursion depth exceeded")
        return real(conn, postings)

    reported = []
    monkeypatch.setattr(poll, "ingest", ingest)
    monkeypatch.setattr(
        poll.error_reports, "report", lambda e, where, echo=True: reported.append((e, where))
    )
    r = poll.poll_feeds(
        conn, feeds, fetch=lambda f: bad if f["type"] == "greenhouse" else good, log=lambda _: None
    )
    assert r.new == 1
    assert [(type(e), where) for e, where in reported] == [
        (RecursionError, "poll: storing greenhouse:acme")
    ]
    runs = [tuple(row) for row in conn.execute("SELECT label, ok, seen, error FROM feed_run")]
    assert runs == [
        ("greenhouse:acme", 0, 1, "storing: RecursionError: maximum recursion depth exceeded"),
        ("arbeitnow", 1, 1, None),
    ]


def test_poll_stores_later_feeds_after_a_two_city_worldwide_remote_posting(tmp_path):
    """HIR-838: the posting that used to crash the city lookup, end to end through a poll."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    feeds = [{"type": "greenhouse", "token": "first"}, {"type": "greenhouse", "token": "acme"}]
    text = "Fully remote, work from anywhere in the world. Our product team sits in Munich."
    first = [Posting("greenhouse", "9", "", "Remoteco", "AI Engineer", "Berlin / Munich", text)]
    good = [Posting("greenhouse", "1", "", "Acme", "AI Engineer", "Berlin", "Python please")]
    lines = []
    poll.poll_feeds(
        conn, feeds, fetch=lambda f: first if f["token"] == "first" else good, log=lines.append
    )
    assert not any("FAILED" in l for l in lines)
    companies = {row[0] for row in conn.execute("SELECT company FROM job")}
    assert "Acme" in companies


def test_poll_feeds_warns_when_a_known_board_comes_back_empty(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    feed = {"type": "join", "token": "motor-ai", "company": "MOTOR Ai"}
    posting = [
        Posting(
            "join",
            "16835641",
            "https://join.com/companies/motor-ai/16835641-ai-ml-engineer",
            "MOTOR Ai",
            "AI Engineer",
            "Berlin",
            "Python please",
        )
    ]

    lines = []
    poll.poll_feeds(conn, [feed], fetch=lambda f: posting, log=lines.append)
    assert not any("WARNING" in l for l in lines)  # first run, nothing to compare against

    lines.clear()
    poll.poll_feeds(conn, [feed], fetch=lambda f: [], log=lines.append)
    assert any("join:motor-ai: WARNING seen=0 but 1 postings" in l for l in lines)

    lines.clear()  # a search feed with no history stays quiet
    poll.poll_feeds(conn, [{"type": "arbeitnow"}], fetch=lambda f: [], log=lines.append)
    assert not any("WARNING" in l for l in lines)


def test_poll_totals_include_the_blank_company_count(tmp_path):
    """HIR-207: a feed posting with no company is refused, and the poll's own total says so
    — without that the only trace of it would be the per-feed line."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    feeds = [{"type": "arbeitsagentur", "search": "KI"}, {"type": "arbeitnow"}]
    blank = [Posting("arbeitsagentur", "x1", "", "", "AI Engineer", "Berlin", "Python please")]
    good = [Posting("arbeitnow", "y1", "", "Acme", "AI Engineer", "Berlin", "Python please")]

    r = poll.poll_feeds(
        conn,
        feeds,
        fetch=lambda f: blank if f["type"] == "arbeitsagentur" else good,
        log=lambda *_: None,
    )
    assert (r.seen, r.new, r.skipped_company) == (2, 1, 1)
    assert (
        conn.execute(
            "SELECT count(*) FROM job WHERE company IS NULL OR trim(company)=''"
        ).fetchone()[0]
        == 0
    )


def test_poll_totals_include_the_agency_count(tmp_path):
    """HIR-220: the nightly report is where a person sees how many postings the agency
    screen turned away, and a jump there is the signal the word list caught an employer."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    feeds = [{"type": "arbeitsagentur", "search": "KI"}, {"type": "arbeitnow"}]
    agency = [
        Posting(
            "arbeitsagentur",
            "x1",
            "",
            "Randstad Digital Germany",
            "AI Engineer",
            "Hamburg",
            "Python please",
        )
    ]
    good = [Posting("arbeitnow", "y1", "", "Celonis SE", "AI Engineer", "Berlin", "Python please")]

    r = poll.poll_feeds(
        conn,
        feeds,
        fetch=lambda f: agency if f["type"] == "arbeitsagentur" else good,
        log=lambda *_: None,
    )
    assert (r.seen, r.new, r.skipped_agency) == (2, 1, 1)
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 1


def test_load_feeds_skips_disabled(tmp_path):
    p = tmp_path / "feeds.json"
    p.write_text(
        json.dumps(
            {
                "feeds": [
                    {"type": "arbeitnow", "enabled": True},
                    {"type": "lever", "enabled": False, "token": "x"},
                ]
            }
        )
    )
    assert [f["type"] for f in poll.load_feeds(p)] == ["arbeitnow"]


def test_committed_feeds_config_is_valid():
    for f in poll.load_feeds():
        assert f["type"] in (
            "arbeitnow",
            "arbeitsagentur",
            "jsearch",
            "startup_jobs",
            "greenhouse",
            "lever",
            "ashby",
            "join",
        )


def test_extraction_stores_seniority_on_the_job(conn):
    from app.extract import Seniority

    def fn(text, tax, model):
        x = fake_extract([Mention("python", "required", "Python")])(text, tax, model)
        x.seniority = Seniority("junior", "stated", "Junior")
        return x

    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    row = conn.execute(
        "SELECT seniority, seniority_basis, seniority_signal FROM job WHERE id=1"
    ).fetchone()
    assert tuple(row) == ("junior", "stated", "Junior")


def test_select_feeds_by_label():
    import pytest

    feeds = [
        {"type": "arbeitnow"},
        {"type": "ashby", "token": "jupus"},
        {"type": "startup_jobs", "search": "AI engineer"},
    ]
    assert poll.select_feeds(feeds, []) == feeds
    assert poll.select_feeds(feeds, ["ashby:jupus"]) == [feeds[1]]
    assert poll.select_feeds(feeds, ["startup_jobs:AI engineer", "arbeitnow"]) == [
        feeds[0],
        feeds[2],
    ]
    with pytest.raises(ValueError, match="ashby:nope"):
        poll.select_feeds(feeds, ["ashby:nope"])


def test_extract_pending_sends_the_title_with_the_text(conn):
    seen = []

    def fn(text, tax, model):
        seen.append(text)
        return fake_extract([])(text, tax, model)

    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    assert seen and all(t.startswith("AI Engineer\n\nPython and RAG job") for t in seen)


def test_store_extraction_keeps_rejects_and_replaces_them_on_re_extract(conn):
    job_id = conn.execute("SELECT id FROM job ORDER BY id LIMIT 1").fetchone()[0]
    v = extractor_version(TAX, "m")
    first = Extraction(
        extractor_version=v,
        taxonomy_version=TAX.version,
        rejected=[
            {
                "item": {"skill_id": "python", "requirement": "required", "raw_text": "Pythn"},
                "reason": "raw_text not found in job text",
            },
            {"item": "junk", "reason": "not an object"},
        ],
    )
    pipeline.store_extraction(conn, job_id, first)
    rows = conn.execute(
        "SELECT reason, skill_id, raw_text, extractor_version FROM extraction_reject"
        " WHERE job_id=? ORDER BY id",
        (job_id,),
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("raw_text not found in job text", "python", "Pythn", v),
        ("not an object", None, None, v),
    ]

    pipeline.store_extraction(
        conn, job_id, Extraction(extractor_version=v, taxonomy_version=TAX.version)
    )
    assert (
        conn.execute("SELECT count(*) FROM extraction_reject WHERE job_id=?", (job_id,)).fetchone()[
            0
        ]
        == 0
    )


def test_a_second_extraction_on_the_same_database_skips(conn, tmp_path):
    import fcntl

    path = next(r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main")
    called = []

    def fn(text, tax, model):
        called.append(text)
        return fake_extract([])(text, tax, model)

    with open(path + ".extract.lock", "w") as fh:  # another run holds the lock
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)
    assert r.skipped_busy and r.attempted == 0 and not called
    assert "skipped" in r.line()
    # released: the next run extracts the pending jobs
    assert pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None).attempted == 3


# --- the default model call (HIR-210) ---------------------------------------------------


def test_extract_pending_makes_the_real_call_itself_when_none_is_passed(conn, monkeypatch):
    """Every caller outside the tests used to build the same one-line wrapper around the
    stage-2 call. Left out, extract_pending builds it, and uses a client handed to it
    rather than creating one — which is how the API keeps its own."""
    seen = {}

    def fake_extract_call(text, tax, client, model):
        seen["client"], seen["model"] = client, model
        return Extraction(
            mentions=[Mention("python", "required", "Python")],
            extractor_version=extractor_version(tax, model),
            taxonomy_version=tax.version,
        )

    monkeypatch.setattr(pipeline, "extract", fake_extract_call)
    monkeypatch.setattr(
        pipeline, "make_client", lambda: (_ for _ in ()).throw(AssertionError("made a client"))
    )
    r = pipeline.extract_pending(conn, TAX, client="the-api's-client", log=lambda *_: None)
    assert (r.attempted, r.succeeded) == (3, 3)
    assert seen["client"] == "the-api's-client"
    assert seen["model"] == pipeline.DEFAULT_MODEL  # ...and the current model, unasked


def test_the_default_call_creates_no_client_until_there_is_a_job_to_read(conn, monkeypatch):
    """So a process with no credentials can still reach extraction with nothing pending —
    which is what lets the API boot without them."""
    monkeypatch.setattr(
        pipeline, "make_client", lambda: (_ for _ in ()).throw(AssertionError("made a client"))
    )
    conn.execute("DELETE FROM job")
    conn.commit()
    assert pipeline.extract_pending(conn, TAX, log=lambda *_: None).attempted == 0


# --- HIR-176: a posting dropped for reading blank twice is not stored again by its feed ---


def _feed_postings():
    return [
        Posting(
            "arbeitnow", f"a{i}", "", f"Co{i}", "AI Engineer", "Berlin", f"Python and RAG job {i}"
        )
        for i in range(3)
    ]


def _drop_all(conn, model="m"):
    for _ in range(pipeline.BLANK_READ_LIMIT):
        pipeline.extract_pending(conn, TAX, _blank, model, log=lambda *_: None)
    v = extractor_version(TAX, model)
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    assert (
        conn.execute("SELECT count(*) FROM job WHERE unreadable_version=?", (v,)).fetchone()[0] == 3
    )
    assert conn.execute("SELECT count(*) FROM dropped_posting").fetchone()[0] == 0


def _poll(conn, postings, lines=None):
    log = lines.append if lines is not None else (lambda *_: None)
    return poll.poll_feeds(conn, [{"type": "arbeitnow"}], fetch=lambda f: postings, log=log)


def test_a_dropped_posting_is_not_stored_again_by_the_feed_that_carried_it(conn):
    """HIR-679: marked jobs stay in place with their job_source rows, so the feed sees them
    as still_listed rather than creating new rows or queuing re-reads for the same version."""
    _drop_all(conn)
    r = _poll(conn, _feed_postings())
    assert (r.seen, r.new, r.still_listed, r.skipped_unreadable) == (3, 0, 3, 0)
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    assert pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None).attempted == 0


def test_only_the_dropped_posting_is_passed_over(conn):
    """A posting the feed has never listed before is stored as usual next to a marked one."""
    _drop_all(conn)
    fresh = Posting("arbeitnow", "b9", "", "NewCo", "AI Engineer", "Berlin", "Python and RAG, new")
    r = _poll(conn, _feed_postings()[:1] + [fresh])
    assert (r.new, r.still_listed, r.skipped_unreadable) == (1, 1, 0)


def test_the_same_id_on_another_source_is_not_passed_over(conn):
    """With the row kept (HIR-679), the same company/title/city merges into the existing job,
    while a distinct posting sharing source_job_id='a0' on another source is stored normally."""
    _drop_all(conn)
    same_co = Posting(
        "startup_jobs", "a0", "", "Co0", "AI Engineer", "Berlin", "Python and RAG job 0"
    )
    assert ingest_one(conn, same_co, skip_dropped=True).kind == "merged"
    other = Posting(
        "startup_jobs", "a1", "", "OtherCo", "AI Engineer", "Berlin", "Python and RAG distinct role"
    )
    assert ingest_one(conn, other, skip_dropped=True).is_new is True


def test_a_change_of_extractor_version_gives_a_dropped_posting_a_fresh_try(conn):
    """Not permanent: a new extractor version re-queues jobs marked under the old version
    with blank_extractions already reset to 0."""
    _drop_all(conn, model="m")
    assert pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None).attempted == 0
    r = pipeline.extract_pending(conn, TAX, fake_extract([]), "m2", log=lambda *_: None)
    assert r.attempted == 3
    assert conn.execute("SELECT count(*) FROM dropped_posting").fetchone()[0] == 0
    assert (
        conn.execute("SELECT count(*) FROM job WHERE unreadable_version IS NOT NULL").fetchone()[0]
        == 0
    )


def test_a_run_at_the_same_version_keeps_the_memory(conn):
    _drop_all(conn)
    r = pipeline.extract_pending(conn, TAX, fake_extract([]), "m", log=lambda *_: None)
    assert r.attempted == 0
    v = extractor_version(TAX, "m")
    assert (
        conn.execute("SELECT count(*) FROM job WHERE unreadable_version=?", (v,)).fetchone()[0] == 3
    )
    assert _poll(conn, _feed_postings()).new == 0


def test_a_posting_added_by_hand_is_stored_even_if_its_feed_copy_was_dropped(conn):
    """With the row kept (HIR-679), re-ingesting matches the existing row and the feed
    continues following it without creating duplicates."""
    _drop_all(conn)
    assert ingest_one(conn, _feed_postings()[0]).kind in ("still_listed", "merged", "new")
    r = _poll(conn, _feed_postings()[:1])
    assert (r.new, r.still_listed, r.skipped_unreadable) == (0, 1, 0)


def test_a_dropped_hand_added_posting_is_not_remembered(tmp_path):
    """Hand-added postings are never written to dropped_posting either."""
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    ingest_one(
        c,
        Posting("paste", "", "", "Acme", "AI Engineer", None, "Python"),
        require_city=False,
        trust_title=True,
    )
    ingest_one(
        c,
        Posting("url", "u1", "https://x/u1", "Beta", "AI Engineer", "Berlin", "RAG"),
        trust_title=True,
    )
    for _ in range(pipeline.BLANK_READ_LIMIT):
        pipeline.extract_pending(c, TAX, _blank, "m", log=lambda *_: None)
    assert c.execute("SELECT count(*) FROM dropped_posting").fetchone()[0] == 0
    assert (
        c.execute("SELECT count(*) FROM job WHERE unreadable_version IS NOT NULL").fetchone()[0]
        == 2
    )


def test_a_job_merged_from_two_feeds_is_remembered_under_both(conn):
    """Keeping the row preserves both job_source links, so neither feed re-adds or re-queues it."""
    twin = Posting("startup_jobs", "s7", "", "Co0", "AI Engineer", "Berlin", "Python and RAG job 0")
    assert ingest_one(conn, twin).kind == "merged"
    _drop_all(conn)
    kept = {tuple(r) for r in conn.execute("SELECT source, source_job_id FROM job_source")}
    assert {("arbeitnow", "a0"), ("startup_jobs", "s7")} <= kept
    assert conn.execute("SELECT count(*) FROM dropped_posting").fetchone()[0] == 0
    assert ingest_one(conn, twin, skip_dropped=True).is_new is False


# --- JSearch monthly cap (HIR-352): past the plan's limit every request is billed ---------


def _jsearch_feed(city):
    return {"type": "jsearch", "search": f"AI engineer in {city}", "country": "us"}


def test_jsearch_feeds_stop_at_the_monthly_cap_and_other_feeds_carry_on(conn):
    fetched, logged = [], []
    feeds = [
        _jsearch_feed("Boston"),
        _jsearch_feed("Austin"),
        _jsearch_feed("London"),
        {"type": "arbeitnow"},
    ]
    poll.poll_feeds(
        conn,
        feeds,
        fetch=lambda f: fetched.append(poll.feed_label(f)) or [],
        log=logged.append,
        jsearch_cap=2,
    )
    assert fetched == [
        "jsearch:AI engineer in Boston",
        "jsearch:AI engineer in Austin",
        "arbeitnow",
    ]
    assert any("jsearch:AI engineer in London: SKIPPED" in line for line in logged)
    month = poll.datetime.now(poll.timezone.utc).strftime("%Y-%m")
    assert poll.jsearch_requests(conn, month) == 2
    # The next poll the same month fetches no JSearch feed at all.
    fetched.clear()
    poll.poll_feeds(
        conn,
        feeds,
        fetch=lambda f: fetched.append(poll.feed_label(f)) or [],
        log=logged.append,
        jsearch_cap=2,
    )
    assert fetched == ["arbeitnow"]


def test_jsearch_requests_count_failed_runs_and_only_this_month(conn):
    feed = _jsearch_feed("Boston")
    poll.record_run(conn, feed, [], day="2026-11-03")
    poll.record_run(conn, feed, None, "HTTPError: 500", day="2026-11-04")
    poll.record_run(conn, feed, [], day="2026-10-31")
    poll.record_run(conn, {"type": "arbeitnow"}, [], day="2026-11-04")
    assert poll.jsearch_requests(conn, "2026-11") == 2
    assert poll.jsearch_requests(conn, "2026-10") == 1


def test_the_cap_is_well_under_the_plan():
    from app.sources import jsearch

    assert jsearch.MONTHLY_CAP == 5000  # the plan allows 10,000, then bills each request
    assert jsearch.MIN_INTERVAL_S >= 0.2  # the plan allows 5 requests a second


def _counting_extract():
    calls = []
    inner = fake_extract([Mention("python", "required", "Python")])

    def fn(text, tax, model):
        calls.append(text)
        return inner(text, tax, model)

    return fn, calls


def test_an_empty_list_of_jobs_reads_nothing(conn):
    """HIR-426: an empty list names no jobs; it must not fall back to the whole queue."""
    fn, calls = _counting_extract()
    r = pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None, job_ids=[])
    assert (r.attempted, calls) == (0, [])
    assert (
        conn.execute("SELECT count(*) FROM job WHERE extracted_version IS NULL").fetchone()[0] == 3
    )


def test_an_empty_list_of_jobs_reads_nothing_as_a_batch(conn):
    batches = []
    r = pipeline.extract_pending(
        conn,
        TAX,
        model="m",
        log=lambda *_: None,
        job_ids=[],
        batch=True,
        batch_fn=lambda reqs: batches.append(reqs) or {},
    )
    assert (r.attempted, batches) == (0, [])


def test_no_list_still_reads_the_whole_queue(conn):
    fn, calls = _counting_extract()
    assert pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None).attempted == 3
    assert len(calls) == 3


def test_pending_jobs_and_count_treat_an_empty_list_as_none(conn):
    assert pipeline.pending_jobs(conn, "v1", job_ids=[]) == []
    assert pipeline.pending_count(conn, "v1", job_ids=[]) == 0
    assert pipeline.jobs_needing_extraction(conn, "v1", job_ids=[]) == []
    assert pipeline.closed_reread_skips(conn, "v1", job_ids=[]) == 0
    assert [r["id"] for r in pipeline.pending_jobs(conn, "v1")] == [1, 2, 3]
    assert pipeline.pending_count(conn, "v1") == 3
    assert [r["id"] for r in pipeline.pending_jobs(conn, "v1", job_ids=[2])] == [2]


def test_the_queue_definition_is_asked_only_through_its_public_functions():
    """HIR-426: the planners ask `pending_jobs` / `pending_count`; the raw clause stays private."""
    from pathlib import Path

    app_dir = Path(pipeline.__file__).parent
    users = sorted(
        p.name
        for p in app_dir.rglob("*.py")
        if "_pending_clause" in p.read_text() and p.name != "pipeline.py"
    )
    assert users == []


# HIR-576: a poll of one board (`poll --only`) must not pay to re-read the whole database.
# On 30 Nov and 2 Dec the inbox scan's board-only poll, run against a stale database
# copy, queued ~950 re-reads each time and submitted them three times over.
def test_first_reads_only_leaves_the_version_bump_rereads_for_the_full_poll(conn):
    fn = fake_extract([Mention("python", "required", "Python")])
    pipeline.extract_pending(conn, TAX, fn, "m", log=lambda *_: None)  # all 3 read at "m"
    ingest_one(
        conn=conn,
        p=Posting(
            "arbeitnow", "new", "", "NewCo", "AI Engineer", "Berlin", "Python job, never read"
        ),
    )
    r = pipeline.extract_pending(conn, TAX, fn, "m2", log=lambda *_: None, first_reads_only=True)
    assert (r.attempted, r.reread_queued) == (1, 0)
    stale = conn.execute(
        "SELECT count(*) FROM job WHERE extracted_version = ?", (extractor_version(TAX, "m"),)
    ).fetchone()[0]
    assert stale == 3  # still waiting for the full poll
    r = pipeline.extract_pending(conn, TAX, fn, "m2", log=lambda *_: None)
    assert (r.attempted, r.reread_queued) == (3, 3)


# --- HIR-679: mark unreadable / re-read-failed instead of deleting -------------------------


def test_hir679_never_read_blank_twice_stays_in_db_and_leaves_queue_and_dashboard(conn):
    from app import queries as q

    v = extractor_version(TAX, "m")
    pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None)
    r = pipeline.extract_pending(conn, TAX, _blank, "m", log=lambda *_: None)
    assert sorted(j for j, _ in r.marked_unreadable) == [1, 2, 3]
    assert r.reread_failed == [] and r.dropped == []
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    assert pipeline.jobs_needing_extraction(conn, v) == []
    now = "2026-12-27T12:00:00Z"
    assert all(q.is_public(conn, jid) is False for jid in (1, 2, 3))
    assert q.list_jobs(conn, q.Filters(), now)["jobs"] == []
    assert q.stats(conn, now, len(TAX.skills))["jobs"] == 0


def test_hir679_previously_read_job_survives_two_blank_rereads_with_skills_intact(conn):
    from app import queries as q

    v1 = extractor_version(TAX, "m1")
    v2 = extractor_version(TAX, "m2")
    ok_fn = fake_extract([Mention("python", "required", "Python")])
    pipeline.extract_pending(conn, TAX, ok_fn, "m1", log=lambda *_: None)
    assert (
        conn.execute("SELECT count(*) FROM skill_mention WHERE skill_id='python'").fetchone()[0]
        == 3
    )

    pipeline.extract_pending(conn, TAX, _blank, "m2", log=lambda *_: None)
    r = pipeline.extract_pending(conn, TAX, _blank, "m2", log=lambda *_: None)
    assert r.dropped == [] and r.marked_unreadable == []
    assert sorted(j for j, _ in r.reread_failed) == [1, 2, 3]
    assert "unreadable=0 reread_failed=3" in r.line()
    # Prior reading, skills, and dashboard visibility all stay intact.
    assert [
        tuple(row)
        for row in conn.execute(
            "SELECT extracted_version, read_version, unreadable_version, blank_extractions"
            " FROM job ORDER BY id"
        )
    ] == [(v1, v1, v2, 0)] * 3
    assert (
        conn.execute("SELECT count(*) FROM skill_mention WHERE skill_id='python'").fetchone()[0]
        == 3
    )
    assert pipeline.jobs_needing_extraction(conn, v2) == []
    assert all(q.is_public(conn, jid) is True for jid in (1, 2, 3))


def test_hir679_version_bump_gives_marked_job_two_fresh_tries(conn):
    v2 = extractor_version(TAX, "m2")
    v3 = extractor_version(TAX, "m3")
    pipeline.extract_pending(conn, TAX, _blank, "m2", log=lambda *_: None)
    pipeline.extract_pending(conn, TAX, _blank, "m2", log=lambda *_: None)
    assert (
        conn.execute("SELECT count(*) FROM job WHERE unreadable_version=?", (v2,)).fetchone()[0]
        == 3
    )
    assert sorted(r["id"] for r in pipeline.jobs_needing_extraction(conn, v3)) == [1, 2, 3]

    # One blank read under v3 leaves blank_extractions=1 and unreadable_version=v2.
    r1 = pipeline.extract_pending(conn, TAX, _blank, "m3", log=lambda *_: None)
    assert r1.marked_unreadable == [] and r1.reread_failed == []
    assert [
        tuple(row)
        for row in conn.execute("SELECT unreadable_version, blank_extractions FROM job ORDER BY id")
    ] == [(v2, 1)] * 3
    # Second blank read under v3 marks it for v3.
    r2 = pipeline.extract_pending(conn, TAX, _blank, "m3", log=lambda *_: None)
    assert sorted(j for j, _ in r2.marked_unreadable) == [1, 2, 3]
    assert (
        conn.execute("SELECT count(*) FROM job WHERE unreadable_version=?", (v3,)).fetchone()[0]
        == 3
    )


def test_hir679_per_run_cap_stops_marking_at_20(tmp_path):
    c = db.connect(tmp_path / "cap.db")
    db.migrate(c)
    for i in range(25):
        ingest_one(
            c,
            Posting(
                "arbeitnow", f"c{i}", "", f"CapCo{i}", "AI Engineer", "Berlin", f"Python role {i}"
            ),
        )
    # Seed each job with one prior blank read so this single run triggers 25 second-blank events.
    c.execute("UPDATE job SET blank_extractions = 1")
    c.commit()
    r = pipeline.extract_pending(c, TAX, _blank, "m", log=lambda *_: None)
    assert len(r.marked_unreadable) + len(r.reread_failed) == pipeline.UNREADABLE_MARK_CAP == 20
    assert r.stopped_marking is True
    assert "stopped_marking=cap(20)" in r.line()
    assert (
        c.execute("SELECT count(*) FROM job WHERE unreadable_version IS NOT NULL").fetchone()[0]
        == 20
    )
    assert c.execute("SELECT count(*) FROM job WHERE unreadable_version IS NULL").fetchone()[0] == 5
