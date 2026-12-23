"""The stored-data rules of HIR-495 (app/invariants.py): on a database the app wrote the
normal way every rule holds, and each rule catches the one row a test breaks it with.

Every rule has a way to break it below (`BREAK`); a rule added without one fails
`test_every_rule_has_a_breaking_case`, so a check that can never fire cannot slip in.
"""

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from app import db, invariants, repair
from app.extract import Degree, Extraction, German, Mention, Production, Seniority
from app.ingest import ingest_one
from app.pipeline import store_extraction
from app.sources import Posting

WHEN = "2026-11-20T07:00:00Z"
BODY = (
    " We build retrieval and agent systems for customers. You write Python every day, ship"
    " services in Docker containers and train models in PyTorch. The team is small and"
    " reviews each other's work carefully."
) * 4


def add(
    conn,
    company="Acme",
    title="AI Engineer",
    location="Berlin, Germany",
    source="greenhouse",
    sid=None,
):
    p = Posting(
        source,
        sid or f"{company}-{title}-{location}",
        f"https://boards.example/{company}",
        company,
        title,
        location,
        f"{title} at {company}." + BODY,
    )
    job_id = ingest_one(conn, p, WHEN, require_city=False, trust_title=True).job_id
    ex = Extraction(
        seniority=Seniority("mid", "stated", "AI Engineer"),
        german=German(None, None, None),
        degree=Degree(None, None, False, None),
        production=Production(None, None, None),
        mentions=[
            Mention("python", "required", "Python"),
            Mention("docker", "required", "Docker"),
            Mention("pytorch", "nice_to_have", "PyTorch", 1),
            Mention("kubernetes", "nice_to_have", "containers", 1),
        ],
        extractor_version="x1",
        taxonomy_version=3,
    )
    text = conn.execute("SELECT description_text FROM job WHERE id=?", (job_id,)).fetchone()[0]
    store_extraction(conn, job_id, ex, "model", text)
    return job_id


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "copy.db")
    db.migrate(c)
    add(c)
    add(c, "Beta", "ML Engineer", "Remote (EMEA)")
    add(c, "Gamma", "Data Scientist", "San Francisco, CA")
    account(c)
    return c


def account(conn, email="ada@example.com"):
    """An account as sign-in will write it (HIR-560; nothing in the app writes one yet):
    a 30-day session, a used 15-minute link, a profile and one saved job."""
    uid = conn.execute(
        "INSERT INTO user (email, created_at, last_seen_at) VALUES (?, ?, ?)", (email, WHEN, WHEN)
    ).lastrowid
    conn.execute("INSERT INTO user_identity VALUES (?, 'email', ?, ?)", (uid, email, WHEN))
    conn.execute(
        "INSERT INTO session VALUES (?, ?, ?, '2026-12-20T07:00:00Z')", (f"{uid:064x}", uid, WHEN)
    )
    conn.execute(
        "INSERT INTO login_token VALUES (?, ?, ?, '2026-11-20T07:15:00Z', '2026-11-20T07:15:00Z')",
        (f"{uid + 1000:064x}", email, WHEN),
    )
    conn.execute('INSERT INTO user_profile VALUES (?, \'{"skills": ["python"]}\', ?)', (uid, WHEN))
    job = conn.execute("SELECT min(id) FROM job").fetchone()[0]
    conn.execute("INSERT INTO user_saved_job VALUES (?, ?, ?)", (uid, job, WHEN))
    conn.commit()
    return uid


def raw(conn, sql, params=()):
    """Write the way a script that skips the app's rules would: no foreign keys."""
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(sql, params)
    conn.commit()


def new_job(conn, **kw):
    n = conn.execute("SELECT count(*) FROM job").fetchone()[0]
    return add(conn, kw.pop("company", f"Zeta{n}"), kw.pop("title", "AI Engineer"), **kw)


def _dup(conn):
    """Ingest merges this (that is dedup working), so it is written past ingest, as a
    pre-HIR-108 row was."""
    raw(
        conn,
        "INSERT INTO job (company, title, city, description_text, first_seen, last_seen, family)"
        " VALUES ('Acme GmbH', 'AI Engineer (m/w/d)', 'Berlin', 'x', ?, ?, 'ai-engineer')",
        (WHEN, WHEN),
    )
    return conn.execute("SELECT max(id) FROM job").fetchone()[0]


def _no_source(conn):
    j = new_job(conn)
    raw(conn, "DELETE FROM job_source WHERE job_id=?", (j,))
    return j


def _remote_and_city(conn):
    j = new_job(conn)
    raw(conn, "INSERT INTO job_place (job_id, place) VALUES (?, 'Remote (EU)')", (j,))
    return j


def _remote_us(conn):
    """Stored as EU-remote, then the title turns out to tie it to the US (HIR-455's case)."""
    j = new_job(conn, location="Remote")
    raw(conn, "UPDATE job SET title='AI Engineer - Remote - USA' WHERE id=?", (j,))
    return j


def _unlogged(conn):
    j = new_job(conn)
    raw(conn, "UPDATE job SET read_version='x2', extracted_version='x2' WHERE id=?", (j,))
    raw(conn, "UPDATE skill_mention SET extractor_version='x2' WHERE job_id=?", (j,))
    return j


def _dropped(conn):
    j = new_job(conn)
    s = conn.execute("SELECT source, source_job_id FROM job_source WHERE job_id=?", (j,)).fetchone()
    raw(conn, "INSERT INTO dropped_posting VALUES (?, ?, 'x1', ?)", (s[0], s[1], WHEN))
    return j


def _proposal(conn):
    j = new_job(conn)
    raw(
        conn,
        "INSERT INTO proposed_skill (job_id, label, raw_text, status) VALUES (?, 'Rust', 'Rust', 'accepted')",
        (j,),
    )
    return conn.execute("SELECT max(id) FROM proposed_skill").fetchone()[0]


def _check(conn):
    j = new_job(conn)
    raw(
        conn,
        "INSERT INTO url_check (url, checked_at, verdict, job_id, feed_had_it) VALUES ('u', ?, 'not_found', ?, 0)",
        (WHEN, j),
    )
    return conn.execute("SELECT max(id) FROM url_check").fetchone()[0]


def _dangling(conn):
    raw(
        conn,
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version, extractor_version)"
        " VALUES (9999, 'python', 'required', 'Python', 3, 'x1')",
    )
    return conn.execute("SELECT max(id) FROM skill_mention").fetchone()[0]


def _saved_copy(conn):
    """A saved job left on a copy after the fold (HIR-591) instead of moved with it."""
    j = new_job(conn)
    raw(conn, "INSERT INTO user_saved_job VALUES (1, ?, ?)", (j, WHEN))
    raw(conn, "UPDATE job SET duplicate_of = (SELECT min(id) FROM job) WHERE id = ?", (j,))
    return conn.execute("SELECT rowid FROM user_saved_job WHERE job_id = ?", (j,)).fetchone()[0]


def _saved_and_archived(conn):
    """The fixture's saved job archived too, written past the site's own clicks (HIR-865)."""
    raw(conn, "INSERT INTO user_archived_job SELECT user_id, job_id, saved_at FROM user_saved_job")
    return conn.execute("SELECT min(rowid) FROM user_saved_job").fetchone()[0]


def _account_row(sql):
    """Break the fixture's account (id 1) with one write; returns what the rule should list."""

    def go(conn):
        raw(conn, sql)
        return 1

    return go


def _upd(sql):
    """Break a fresh job with one UPDATE of its own row(s); `?` is its id."""

    def go(conn):
        j = new_job(conn)
        raw(conn, sql, (j,))
        return j

    return go


BREAK = {
    "company": _upd("UPDATE job SET company='  ' WHERE id=?"),
    "title": _upd("UPDATE job SET title=NULL WHERE id=?"),
    "family": _upd("UPDATE job SET family=NULL WHERE id=?"),
    "family-today": _upd("UPDATE job SET family='research' WHERE id=?"),
    "in-scope": _upd("UPDATE job SET title='Office Manager' WHERE id=?"),
    "no-duplicates": _dup,
    "sighting": _no_source,
    "city-is-a-place": _upd("DELETE FROM job_place WHERE job_id=?"),
    "known-place": _upd("INSERT INTO job_place (job_id, place) VALUES (?, 'Atlantis')"),
    "remote-or-office": _remote_and_city,
    "remote-is-eu": _remote_us,
    "timestamp-shape": _upd("UPDATE job SET last_seen='2026-11-20T07:00:00+00:00' WHERE id=?"),
    "seen-order": _upd("UPDATE job SET first_seen='2026-12-01T00:00:00Z' WHERE id=?"),
    "seen-covers-sightings": _upd(
        "UPDATE job_source SET last_seen='2026-12-01T00:00:00Z' WHERE job_id=?"
    ),
    "feed-id": _upd("UPDATE job_source SET source_job_id=NULL WHERE job_id=?"),
    "repost-count": _upd("UPDATE job SET repost_count=3 WHERE id=?"),
    "no-fake-sites": _upd("UPDATE job_source SET url='https://kerjainti.web.id/x' WHERE job_id=?"),
    "read-has-skills": _upd("DELETE FROM skill_mention WHERE job_id=?"),
    "one-reading": _upd("UPDATE skill_mention SET extractor_version='x0' WHERE job_id=?"),
    "unread-no-skills": _upd("UPDATE job SET read_version=NULL, extracted_version=NULL WHERE id=?"),
    "known-skill": _upd(
        "UPDATE skill_mention SET skill_id='no-such-skill' WHERE job_id=? AND skill_id='python'"
    ),
    "grounded": _upd(
        "UPDATE skill_mention SET raw_text='COBOL' WHERE job_id=? AND skill_id='python'"
    ),
    "groups-have-partners": _upd(
        "UPDATE skill_mention SET alternative_group=NULL WHERE job_id=? AND skill_id='pytorch'"
    ),
    "whole-answers": _upd("UPDATE job SET seniority_basis=NULL WHERE id=?"),
    "version-stamps": _upd("UPDATE job SET read_version=NULL WHERE id=?"),
    "blank-twice-dropped": _upd("UPDATE job SET blank_extractions=2 WHERE id=?"),
    "reading-logged": _unlogged,
    "dropped-stays-dropped": _dropped,
    "proposal-resolved": _proposal,
    "check-consistent": _check,
    "no-dangling-links": _dangling,
    "account-time-shape": _account_row(
        "UPDATE user_saved_job SET saved_at = '2026-11-20 07:00' WHERE user_id = 1"
    ),
    "session-30-days": _account_row(
        "UPDATE session SET expires_at = '2026-12-20T07:00:01Z' WHERE user_id = 1"
    ),
    "login-link-15-min": _account_row(
        "UPDATE login_token SET used_at = '2026-11-20T07:15:01Z' WHERE rowid = 1"
    ),
    "saved-job-live": _saved_copy,
    "saved-or-archived": _saved_and_archived,
    "employer-today": _upd(
        "UPDATE job SET company='Loomans & Matz AG',"
        " description_text='On behalf of KPMG we are hiring.' WHERE id=?"
    ),
    "title-today": _upd("UPDATE job SET title='AI Engineer (m/w/d) - Berlin' WHERE id=?"),
}


def test_an_archived_job_left_on_a_folded_copy_is_caught(conn):
    """HIR-740: archived jobs follow the saved-job rule, reported as negated rowids."""
    j = new_job(conn)
    raw(conn, "INSERT INTO user_archived_job VALUES (1, ?, ?)", (j, WHEN))
    assert invariants.saved_retired_copy(conn) == []
    raw(conn, "UPDATE job SET duplicate_of = (SELECT min(id) FROM job) WHERE id = ?", (j,))
    rowid = conn.execute("SELECT rowid FROM user_archived_job WHERE job_id = ?", (j,)).fetchone()[0]
    assert invariants.saved_retired_copy(conn) == [-rowid]


def test_an_archived_job_with_a_time_in_another_format_is_caught(conn):
    j = new_job(conn)
    raw(conn, "INSERT INTO user_archived_job VALUES (1, ?, '2026-11-20 07:00')", (j,))
    assert invariants.account_time_shape(conn) == [1]


def test_a_deleted_accounts_rows_left_behind_are_dangling_links(conn):
    """A delete written past the app, with foreign keys off, leaves the account's rows."""
    raw(conn, "DELETE FROM user WHERE id = 1")
    profile = conn.execute("SELECT rowid FROM user_profile WHERE user_id = 1").fetchone()[0]
    assert profile in invariants.dangling_link(conn)


def test_a_job_queued_for_a_re_read_keeps_its_stamps_legal(conn):
    """HIR-500: 'up to date for' empty with 'read under' set is a queued re-read, not a
    broken row; the other way round is still caught (the BREAK case above)."""
    j = new_job(conn)
    raw(conn, "UPDATE job SET extracted_version=NULL WHERE id=?", (j,))
    assert invariants.version_stamps_disagree(conn) == []
    raw(conn, "UPDATE job SET extracted_version='x1', read_version=NULL WHERE id=?", (j,))
    assert invariants.version_stamps_disagree(conn) == [j]


def test_a_company_repair_that_shortens_a_title_breaks_no_stamp_rule(conn):
    """HIR-500: the repair queues a re-read by clearing 'up to date for' only."""
    j = new_job(conn)
    raw(conn, "UPDATE job SET company=NULL, title='ML Engineer | Jamino' WHERE id=?", (j,))
    repair.repair_companies(conn, fetch_page=_dead)
    conn.commit()
    row = conn.execute("SELECT title, read_version, extracted_version FROM job WHERE id=?", (j,))
    row = row.fetchone()
    assert row["title"] == "ML Engineer" and row["extracted_version"] is None
    assert row["read_version"] == "x1"
    assert invariants.version_stamps_disagree(conn) == []


def test_a_job_whose_text_was_replaced_is_not_ungrounded_while_queued(conn):
    """HIR-1212: new text clears 'up to date for' and queues a re-read; the old quotes stay
    on show until then and are not a broken row. Once read again, a missing quote counts."""
    j = new_job(conn)
    raw(
        conn,
        "UPDATE job SET description_text='Rust only.', extracted_version=NULL WHERE id=?",
        (j,),
    )
    assert invariants.ungrounded_quote(conn) == []
    raw(conn, "UPDATE job SET extracted_version='x1' WHERE id=?", (j,))
    assert invariants.ungrounded_quote(conn) == [j]


def _dead(url):
    raise OSError("gone")


def test_every_rule_holds_on_data_the_app_wrote(conn):
    broken = {r["key"]: r["examples"] for r in invariants.run(conn) if r["broken"]}
    assert broken == {}


def test_every_rule_has_a_breaking_case():
    assert sorted(BREAK) == sorted(r.key for r in invariants.RULES)


@pytest.mark.parametrize("key", sorted(BREAK))
def test_each_rule_catches_the_row_that_breaks_it(conn, key):
    bad = BREAK[key](conn)
    rule = next(r for r in invariants.RULES if r.key == key)
    assert bad in rule.check(conn)


def test_every_rule_names_a_known_guard_and_a_source():
    for r in invariants.RULES:
        assert r.guard in (
            invariants.CONSTRAINT,
            invariants.PROPERTY,
            invariants.EVERY_STATE,
            invariants.MONITOR,
        )
        assert r.sentence.endswith(".") and r.source and r.consequence


def test_the_check_runs_read_only_and_prints_one_row_per_rule(conn, tmp_path, capsys):
    conn.close()
    assert invariants.main([str(tmp_path / "copy.db")]) == 0
    out = capsys.readouterr().out
    assert (
        len([l for l in out.splitlines() if l.startswith("| ") and "---" not in l])
        == len(invariants.RULES) + 1
    )
    ro = db.connect_readonly(tmp_path / "copy.db")
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("DELETE FROM job")


def test_json_output_carries_counts_and_at_most_five_examples(conn, tmp_path, capsys):
    for _ in range(7):
        BREAK["company"](conn)
    conn.close()
    invariants.main([str(tmp_path / "copy.db"), "--json"])
    company = next(r for r in json.loads(capsys.readouterr().out) if r["key"] == "company")
    assert company["broken"] == 7 and len(company["examples"]) == 5


@pytest.mark.parametrize(
    "path", ["/var/lib/hiring-radar/hiring-radar.db", "/var/lib/hiring-radar/../hiring-radar/x.db"]
)
def test_the_live_database_is_refused(path):
    with pytest.raises(SystemExit, match="live database"):
        invariants.main([path])


def test_the_live_database_is_refused_behind_a_folder_link(tmp_path, monkeypatch):
    """The live folder named through a link, as /var is on a Mac (HIR-615): the guard
    refuses it by either spelling."""
    real = tmp_path / "private" / "live"
    real.mkdir(parents=True)
    link = tmp_path / "live"
    link.symlink_to(real)
    monkeypatch.setattr(invariants, "LIVE_DIR", link)
    for path in (link / "hiring-radar.db", real / "hiring-radar.db"):
        with pytest.raises(SystemExit, match="live database"):
            invariants.refuse_live(path)
    invariants.refuse_live(tmp_path / "copy.db")


def test_a_copy_retired_into_another_job_breaks_no_rule(conn):
    """A retired copy (HIR-591) keeps its row, city and reading stamp but has no sightings,
    places or skills: no rule over jobs may list it, nor the job it went into. The kept job
    is the newer id here, so the duplicates rule cannot pass by listing only the newer row."""
    from app.repair import merge_jobs

    copy = new_job(conn, company="Delta", title="Research Engineer")
    kept = new_job(conn, company="Omega", title="Applied Scientist")
    assert kept != copy
    # Same name and title, as two copies of one posting stored before dedup knew better.
    raw(conn, "UPDATE job SET company = 'Delta', title = 'Research Engineer' WHERE id = ?", (kept,))
    conn.execute("PRAGMA foreign_keys = ON")
    merge_jobs(conn, kept, copy, retire=True)
    conn.commit()
    assert conn.execute("SELECT duplicate_of FROM job WHERE id = ?", (copy,)).fetchone()[0] == kept
    broken = {r["key"]: r["examples"] for r in invariants.run(conn) if r["broken"]}
    assert broken == {}


def _remote_only(conn, location, text, url=None, title="AI Engineer"):
    """A job stored under Remote (EU) alone, with its location, text and link as given.
    Ingested as "Remote" so it is filed under Remote (EU) only, then rewritten."""
    j = new_job(conn, location="Remote")
    raw(
        conn,
        "UPDATE job SET location_raw=?, city=NULL, title=?, description_text=? WHERE id=?",
        (location, title, text, j),
    )
    if url:
        raw(conn, "UPDATE job_source SET url=? WHERE job_id=?", (url, j))
    places = {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id=?", (j,))}
    assert places == {"Remote (EU)"}
    return j


WORLDWIDE = "Join our fully remote global team. You can work from anywhere in the world." + BODY


@pytest.mark.parametrize(
    "location, url",
    [
        # Job 3116 (HIR-825): BairesDev, found by a New York search on Vaia.
        (
            "New York, NY",
            "https://talents.vaia.com/companies/bairesdev/new-york/ai-engineer-remote-1",
        ),
        # The search's own "Remote (US)" beside the town hides the worldwide text.
        ("New York; Remote (US)", None),
        # A worldwide-remote job found by an Amsterdam search (HIR-806).
        ("Amsterdam, Netherlands", None),
    ],
)
def test_a_worldwide_remote_job_under_a_search_town_is_not_flagged(conn, location, url):
    """HIR-906: the check reads the job with the place rules collection uses, every stored
    link, with and without its stored location, so the search's town does not count."""
    j = _remote_only(conn, location, WORLDWIDE, url)
    assert j not in invariants.remote_not_eu(conn)


def test_a_us_only_job_under_remote_eu_is_still_flagged(conn):
    j = _remote_only(
        conn,
        "Remote (US)",
        "This is a fully remote role open only to candidates in the United States." + BODY,
        title="AI Engineer - Remote - USA",
    )
    assert j in invariants.remote_not_eu(conn)


@pytest.mark.parametrize("location", ["Remote (US)", "Remote, Canada", "Remote - India"])
def test_a_non_eu_remote_job_saying_only_fully_remote_is_flagged(conn, location):
    """HIR-977: read without its location, ordinary wording gives Remote (EU), so the
    location may be set aside only for a job that says it is remote worldwide."""
    j = _remote_only(conn, location, "This is a fully remote position." + BODY)
    assert j in invariants.remote_not_eu(conn)


def _same_title_twice(conn, company):
    """Two jobs under one name and one title, written past ingest as `_dup` is."""
    for city in ("San Francisco", "Berlin"):
        raw(
            conn,
            "INSERT INTO job (company, title, city, description_text, first_seen, last_seen,"
            " family) VALUES (?, 'Founding AI Engineer', ?, 'x', ?, ?, 'ai-engineer')",
            (company, city, WHEN, WHEN),
        )
    return conn.execute("SELECT max(id) FROM job").fetchone()[0]


def test_a_recruiters_jobs_with_one_title_are_not_duplicates(conn):
    """HIR-977: under a name that posts for many employers (HIR-817), dedup keeps the
    same title apart on purpose, so the check does not report it."""
    j = _same_title_twice(conn, "Clera")
    assert j not in invariants.duplicate_postings(conn)


def test_one_employers_jobs_with_one_title_are_still_duplicates(conn):
    j = _same_title_twice(conn, "Omega Labs")
    assert j in invariants.duplicate_postings(conn)


def _load_fix_employer_names():
    path = Path(__file__).resolve().parent.parent / "scripts" / "fix_employer_names.py"
    spec = importlib.util.spec_from_file_location("fix_employer_names_for_invariants", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_employer_drift_lists_only_recruiter_named_job(tmp_path):
    """HIR-795: a recruiter-named job where today's rule gives the employer is listed;
    a clean job is not."""
    c = db.connect(tmp_path / "employer.db")
    db.migrate(c)
    recruiter = add(c, company="Acme", title="AI Engineer")
    clean = add(c, company="Beta", title="ML Engineer")
    raw(
        c,
        "UPDATE job SET company='Loomans & Matz AG',"
        " description_text='On behalf of KPMG we are hiring.' WHERE id=?",
        (recruiter,),
    )
    assert invariants.employer_drift(c) == [recruiter]
    assert clean not in invariants.employer_drift(c)
    row = next(r for r in invariants.run(c) if r["key"] == "employer-today")
    assert row["broken"] == 1 and row["examples"] == [recruiter]


def test_title_drift_lists_only_untidied_title(tmp_path):
    """HIR-795: a job with board junk in its title is listed; a clean job is not."""
    c = db.connect(tmp_path / "title.db")
    db.migrate(c)
    untidied = add(c, company="Acme", title="AI Engineer")
    clean = add(c, company="Beta", title="ML Engineer")
    raw(c, "UPDATE job SET title='AI Engineer (m/w/d) - Berlin' WHERE id=?", (untidied,))
    assert invariants.title_drift(c) == [untidied]
    assert clean not in invariants.title_drift(c)
    row = next(r for r in invariants.run(c) if r["key"] == "title-today")
    assert row["broken"] == 1 and row["examples"] == [untidied]


def test_retired_copies_are_left_out_of_employer_and_title_drift(tmp_path):
    """HIR-795: a retired duplicate copy with an old employer name and an untidied title
    is excluded from both checks (direct and via invariants.run)."""
    c = db.connect(tmp_path / "retired.db")
    db.migrate(c)
    kept = add(c, company="Acme", title="AI Engineer")
    retired = add(c, company="Beta", title="ML Engineer")
    raw(
        c,
        "UPDATE job SET company='Loomans & Matz AG',"
        " title='AI Engineer (m/w/d) - Berlin',"
        " description_text='On behalf of KPMG we are hiring.',"
        " duplicate_of=? WHERE id=?",
        (kept, retired),
    )
    assert invariants.employer_drift(c) == []
    assert invariants.title_drift(c) == []
    by_key = {r["key"]: r for r in invariants.run(c)}
    assert by_key["employer-today"]["broken"] == 0
    assert by_key["title-today"]["broken"] == 0


def test_employer_repair_and_employer_drift_return_same_job_ids(tmp_path):
    """HIR-795: scripts/fix_employer_names.py and employer_drift share the same helper
    and report the exact same job ids on the same database."""
    fix = _load_fix_employer_names()
    c = db.connect(tmp_path / "same.db")
    db.migrate(c)
    recruiter = add(c, company="Acme", title="AI Engineer")
    raw(
        c,
        "UPDATE job SET company='SportsTechJobs',"
        " description_text='Flo Health is looking for an AI Engineer.' WHERE id=?",
        (recruiter,),
    )
    via_job = add(c, company="Beta", title="ML Engineer")
    raw(
        c,
        "UPDATE job SET company='Primetime',"
        " description_text='We are hiring for a fast-growing scale-up.' WHERE id=?",
        (via_job,),
    )
    slug = add(c, company="Gamma", title="Data Scientist")
    raw(c, "UPDATE job SET company='020 Cisco Systems, Inc.' WHERE id=?", (slug,))
    clean = add(c, company="Delta Labs", title="Research Engineer")
    retired = add(c, company="Epsilon", title="Applied Scientist")
    raw(
        c,
        "UPDATE job SET company='Loomans & Matz AG',"
        " description_text='On behalf of KPMG we are hiring.',"
        " duplicate_of=? WHERE id=?",
        (clean, retired),
    )

    repair_ids = sorted(item["id"] for item in fix.renames(c))
    check_ids = invariants.employer_drift(c)
    run_row = next(r for r in invariants.run(c) if r["key"] == "employer-today")

    assert repair_ids == sorted([recruiter, via_job, slug])
    assert check_ids == repair_ids
    assert run_row["examples"] == repair_ids and run_row["broken"] == len(repair_ids)


def test_readable_list_of_data_rules_includes_every_rule():
    """HIR-795: docs/invariants.md lists every rule in invariants.RULES, including
    employer-today and title-today."""
    doc = (Path(__file__).resolve().parent.parent / "docs" / "invariants.md").read_text(
        encoding="utf-8"
    )
    keys = {r.key for r in invariants.RULES}
    assert {"employer-today", "title-today"} <= keys
    for r in invariants.RULES:
        assert f"`{r.key}`" in doc
