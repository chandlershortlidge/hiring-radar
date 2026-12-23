"""repair-companies (HIR-198): fill blank companies off the stored link, merge the
duplicates that appear, leave what it cannot fix alone."""

import sqlite3

import pytest

from app import db
from app.repair import merge_jobs, merge_open_duplicates, repair_companies, tables_referencing_job

JD = (
    "Senior AI Engineer. Requirements: 5+ years Python, LLM applications, RAG pipelines "
    "and vector databases. Nice to have: Kubernetes, AWS. We build agents in Berlin and "
    "ship to production every week with a small, senior team."
)

PAGE = (
    "<html><head><title>Senior AI Engineer | Jamino</title></head>"
    f"<body><main><p>{JD}</p></main></body></html>"
)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def add_blank_job(conn, url, when, title="Senior AI Engineer | J…", text=JD, company=None):
    cur = conn.execute(
        "INSERT INTO job (company, title, title_key, city, description_text, first_seen, last_seen)"
        " VALUES (?,?,?,?,?,?,?)",
        (company, title, "senior ai engineer j", "Berlin", text, when, when),
    )
    job_id = cur.lastrowid
    conn.execute(
        "INSERT INTO job_source (job_id, source, url, first_seen, last_seen) VALUES (?,?,?,?,?)",
        (job_id, "url", url, when, when),
    )
    conn.commit()
    return job_id


def add_mention(conn, job_id, skill):
    conn.execute(
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
        " taxonomy_version, extractor_version) VALUES (?,?,?,?,3,'v1')",
        (job_id, skill, "required", skill),
    )
    conn.commit()


def test_two_blank_copies_become_one_row_with_a_company(conn):
    a = add_blank_job(conn, "https://jamino.de/jobs/1?utm=x", "2026-11-04T10:00:00Z")
    b = add_blank_job(conn, "https://jamino.de/jobs/1?utm=y", "2026-11-04T11:00:00Z")
    add_mention(conn, a, "python")
    add_mention(conn, b, "python")
    add_mention(conn, b, "rag")
    conn.execute(
        "INSERT INTO extraction_log (job_id, extractor_version, taxonomy_version,"
        " model, raw_output, usage, input_sha256) VALUES (?,?,?,?,?,?,?)",
        (b, "v1", 3, "m", "{}", "{}", "x"),
    )
    conn.commit()

    lines = repair_companies(conn, fetch_page=lambda u: PAGE)
    conn.commit()

    jobs = conn.execute("SELECT * FROM job").fetchall()
    assert len(jobs) == 1 and jobs[0]["id"] == a  # the older row survives
    assert jobs[0]["company"] == "Jamino"
    assert jobs[0]["title"] == "Senior AI Engineer"  # tail stripped, truncation gone
    assert jobs[0]["title_key"] == "senior ai engineer"
    sources = conn.execute(
        "SELECT url FROM job_source WHERE job_id=? ORDER BY first_seen", (a,)
    ).fetchall()
    assert [s["url"] for s in sources] == [
        "https://jamino.de/jobs/1?utm=x",
        "https://jamino.de/jobs/1?utm=y",
    ]
    mentions = {
        r["skill_id"]
        for r in conn.execute("SELECT skill_id FROM skill_mention WHERE job_id=?", (a,))
    }
    assert mentions == {"python"}  # the kept row's reading only, not the union
    assert conn.execute("SELECT count(*) FROM skill_mention").fetchone()[0] == 1
    assert conn.execute("SELECT job_id FROM extraction_log").fetchone()["job_id"] == a

    assert (
        lines[0].company == "Jamino" and lines[0].merged_into is None and lines[0].absorbed is None
    )
    assert lines[1].company == "Jamino" and lines[1].merged_into == a
    assert "merged into #%d" % a in lines[1].line()


def test_dry_run_rolls_back_cleanly(conn):
    add_blank_job(conn, "https://jamino.de/jobs/1", "2026-11-04T10:00:00Z")
    add_blank_job(conn, "https://jamino.de/jobs/1?utm=y", "2026-11-04T11:00:00Z")
    lines = repair_companies(conn, fetch_page=lambda u: PAGE)
    conn.rollback()
    assert len(lines) == 2 and lines[1].merged_into is not None  # the dry run saw the merge
    jobs = conn.execute("SELECT company FROM job").fetchall()
    assert len(jobs) == 2 and all(j["company"] is None for j in jobs)  # and wrote nothing


def test_dead_link_falls_back_to_the_stored_title_then_hostname(conn):
    def dead(url):
        raise OSError("gone")

    # A usable stored title tail:
    a = add_blank_job(
        conn, "https://jamino.de/jobs/1", "2026-11-04T10:00:00Z", title="ML Engineer | Jamino"
    )
    lines = repair_companies(conn, fetch_page=dead)
    conn.commit()
    row = conn.execute("SELECT company, title FROM job WHERE id=?", (a,)).fetchone()
    assert row["company"] == "Jamino" and row["title"] == "ML Engineer"
    assert lines[0].rule == "stored title tail" and "fetch failed" in lines[0].note

    # A truncated stored tail ("J…") is rejected; the hostname answers instead.
    b = add_blank_job(conn, "https://careers.newco.de/jobs/2", "2026-11-04T10:00:00Z")
    lines = repair_companies(conn, fetch_page=dead)
    conn.commit()
    row = conn.execute("SELECT company, title FROM job WHERE id=?", (b,)).fetchone()
    assert row["company"] == "Newco"
    assert row["title"] == "Senior AI Engineer | J…"  # only a used tail trims the title
    assert lines[0].rule == "stored domain"


def test_unresolved_rows_are_listed_and_left_alone(conn):
    def dead(url):
        raise OSError("gone")

    a = add_blank_job(
        conn,
        "https://acto.jobs.personio.com/job/1",
        "2026-11-04T10:00:00Z",
        title="Senior AI Engineer",
    )  # no tail, and the host is an ATS
    lines = repair_companies(conn, fetch_page=dead)
    conn.commit()
    assert lines[0].company is None and "unresolved" in lines[0].line()
    assert conn.execute("SELECT company FROM job WHERE id=?", (a,)).fetchone()["company"] is None


def test_a_gone_job_board_posting_stays_blank_not_named_after_the_board(conn):
    """Job 95 (HIR-211): an employment-agency posting stored with no company whose page
    now answers 410. The board's name is not the employer, so the row is left blank."""

    def gone(url):
        raise OSError("HTTP Error 410: Gone")

    a = add_blank_job(
        conn,
        "https://www.arbeitsagentur.de/jobsuche/jobdetail/10001-1003490922-S",
        "2026-11-04T10:00:00Z",
        title="Senior AI Engineer (w/m/d)",
    )
    conn.execute("UPDATE job_source SET source='arbeitsagentur' WHERE job_id=?", (a,))
    lines = repair_companies(conn, fetch_page=gone)
    conn.commit()
    assert lines[0].company is None
    assert "unresolved" in lines[0].line() and "410" in lines[0].line()
    assert conn.execute("SELECT company FROM job WHERE id=?", (a,)).fetchone()["company"] is None


def test_jobs_with_a_company_are_not_touched(conn):
    add_blank_job(conn, "https://jamino.de/jobs/1", "2026-11-04T10:00:00Z", company="Already Set")
    assert repair_companies(conn, fetch_page=lambda u: PAGE) == []


def test_a_repaired_title_moves_the_job_family_and_queues_a_re_read(conn):
    a = add_blank_job(
        conn, "https://jamino.de/jobs/1", "2026-11-04T10:00:00Z", title="Data Scientist | Jamino"
    )
    conn.execute("UPDATE job SET family='data-scientist', extracted_version='v1' WHERE id=?", (a,))
    add_mention(conn, a, "python")
    # The page's title is an AI engineering role; the stored title said data science.
    repair_companies(conn, fetch_page=lambda u: PAGE)
    conn.commit()
    row = conn.execute(
        "SELECT title, family, extracted_version FROM job WHERE id=?", (a,)
    ).fetchone()
    assert row["title"] == "Senior AI Engineer"
    assert row["family"] == "ai-engineer"  # recomputed from the corrected title
    assert row["extracted_version"] is None  # so the job is read again
    # The old skills stay on the chart until that reading happens.
    assert (
        conn.execute("SELECT count(*) FROM skill_mention WHERE job_id=?", (a,)).fetchone()[0] == 1
    )


def test_a_company_only_repair_leaves_the_family_and_the_stamp_alone(conn):
    # The hostname supplies the company, so the title is not touched.
    a = add_blank_job(
        conn, "https://careers.newco.de/jobs/2", "2026-11-04T10:00:00Z", title="Senior AI Engineer"
    )
    conn.execute("UPDATE job SET family='research', extracted_version='v1' WHERE id=?", (a,))
    conn.commit()

    def dead(url):
        raise OSError("gone")

    repair_companies(conn, fetch_page=dead)
    conn.commit()
    row = conn.execute(
        "SELECT company, title, family, extracted_version FROM job WHERE id=?", (a,)
    ).fetchone()
    assert row["company"] == "Newco" and row["title"] == "Senior AI Engineer"
    assert row["family"] == "research" and row["extracted_version"] == "v1"


def test_merge_moves_a_table_nobody_listed_by_hand(conn):
    """A table added after merge_jobs was written must still be moved, not cascade away."""
    conn.execute(
        "CREATE TABLE job_note ("
        " id INTEGER PRIMARY KEY,"
        " job_id INTEGER NOT NULL REFERENCES job (id) ON DELETE CASCADE,"
        " note TEXT NOT NULL)"
    )
    a = add_blank_job(conn, "https://x/1", "2026-11-04T10:00:00Z", company="Acme")
    b = add_blank_job(conn, "https://x/2", "2026-11-05T10:00:00Z", company="Acme")
    conn.execute("INSERT INTO job_note (job_id, note) VALUES (?, 'keep me')", (b,))
    conn.commit()

    assert ("job_note", "job_id") in tables_referencing_job(conn)
    merge_jobs(conn, a, b)
    conn.commit()
    rows = conn.execute("SELECT job_id, note FROM job_note").fetchall()
    assert [(r["job_id"], r["note"]) for r in rows] == [(a, "keep me")]


def test_merge_moves_the_dropped_jobs_places_to_the_kept_one(conn):
    # HIR-289: a job's places are rows of their own; merging keeps every one of them.
    a = add_blank_job(conn, "https://x/1", "2026-11-04T10:00:00Z", company="Acme")
    b = add_blank_job(conn, "https://x/2", "2026-11-05T10:00:00Z", company="Acme")
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'Munich')", (b,))
    conn.commit()
    merge_jobs(conn, a, b)
    conn.commit()
    rows = conn.execute("SELECT job_id, place FROM job_place ORDER BY place").fetchall()
    assert [(r["job_id"], r["place"]) for r in rows] == [(a, "Berlin"), (a, "Munich")]


def test_merge_refuses_to_run_with_foreign_keys_off(conn):
    a = add_blank_job(conn, "https://x/1", "2026-11-04T10:00:00Z", company="Acme")
    b = add_blank_job(conn, "https://x/2", "2026-11-05T10:00:00Z", company="Acme")
    conn.execute("PRAGMA foreign_keys = OFF")
    with pytest.raises(RuntimeError, match="foreign keys are off"):
        merge_jobs(conn, a, b)
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 2


def test_merge_keeps_one_reading_and_the_record_of_both(conn):
    a = add_blank_job(conn, "https://x/1", "2026-11-04T10:00:00Z", company="Acme")
    b = add_blank_job(conn, "https://x/2", "2026-11-05T10:00:00Z", company="Acme")
    conn.execute("UPDATE job SET extracted_version='v1' WHERE id=?", (a,))
    conn.execute("UPDATE job SET extracted_version='v2' WHERE id=?", (b,))
    add_mention(conn, a, "python")
    add_mention(conn, b, "rag")
    for job_id, version in ((a, "v1"), (b, "v2")):
        conn.execute(
            "INSERT INTO extraction_reject (job_id, reason, item, extractor_version)"
            " VALUES (?,?,?,?)",
            (job_id, "unknown skill", "{}", version),
        )
        conn.execute(
            "INSERT INTO extraction_log (job_id, extractor_version, taxonomy_version,"
            " model, raw_output, usage, input_sha256) VALUES (?,?,?,?,?,?,?)",
            (job_id, version, 3, "m", "{}", "{}", f"sha-{version}"),
        )
    conn.commit()

    merge_jobs(conn, a, b)
    conn.commit()

    row = conn.execute("SELECT extracted_version FROM job WHERE id=?", (a,)).fetchone()
    assert row["extracted_version"] == "v1"  # the kept row's reading
    mentions = {r["skill_id"] for r in conn.execute("SELECT skill_id FROM skill_mention")}
    assert mentions == {"python"}  # the duplicate's dropped
    rejects = [
        r["extractor_version"]
        for r in conn.execute("SELECT extractor_version FROM extraction_reject")
    ]
    assert rejects == ["v1"]
    logs = sorted(
        r["extractor_version"]
        for r in conn.execute("SELECT extractor_version FROM extraction_log WHERE job_id=?", (a,))
    )
    assert logs == ["v1", "v2"]  # both readings stay on the permanent record


def test_merge_jobs_widens_the_seen_window(conn):
    a = add_blank_job(conn, "https://x/1", "2026-11-04T10:00:00Z", company="Acme")
    b = add_blank_job(conn, "https://x/2", "2026-11-01T10:00:00Z", company="Acme")
    conn.execute("UPDATE job SET last_seen='2026-11-06T00:00:00Z' WHERE id=?", (b,))
    merge_jobs(conn, a, b)
    conn.commit()
    row = conn.execute("SELECT first_seen, last_seen FROM job WHERE id=?", (a,)).fetchone()
    assert (
        row["first_seen"] == "2026-11-01T10:00:00Z" and row["last_seen"] == "2026-11-06T00:00:00Z"
    )
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 1


# --- merge-duplicates: fold open copies into the job they copy (HIR-538) -----------------

NOW = "2026-12-01T12:00:00Z"
LONG = " ".join(
    f"{JD} Team {i} owns the {w} service end to end."
    for i, w in enumerate("search ranking billing onboarding payments alerts".split())
)


def add_job(conn, company, title, when, text=LONG, last_seen=None):
    """A job with a company, seen last at `last_seen` (default: when it was first seen)."""
    job_id = add_blank_job(
        conn, f"https://x/{company}/{when}", when, title=title, text=text, company=company
    )
    if last_seen is not None:
        conn.execute("UPDATE job SET last_seen=? WHERE id=?", (last_seen, job_id))
        conn.execute("UPDATE job_source SET last_seen=? WHERE job_id=?", (last_seen, job_id))
        conn.commit()
    return job_id


def test_open_copies_under_other_names_fold_into_the_oldest(conn):
    aws = add_job(
        conn,
        "Amazon Web Services",
        "Software Dev Engineer - Machine Learning",
        "2026-11-20T10:00:00Z",
    )
    sarl = add_job(
        conn, "AWS EMEA SARL", "Software Dev Engineer - Machine Learning", "2026-11-28T10:00:00Z"
    )
    board = add_job(
        conn,
        "The Briefed",
        "Software Dev Engineer - Machine Learning (Berlin)",
        "2026-11-29T10:00:00Z",
    )
    other = add_job(
        conn, "Acme", "Data Engineer", "2026-11-29T11:00:00Z", text="Airflow dbt Snowflake"
    )
    add_mention(conn, sarl, "rag")

    lines = merge_open_duplicates(conn, NOW)
    conn.commit()

    assert [(l.keep, l.drop) for l in lines] == [(aws, sarl), (aws, board)]
    # Retired, not deleted (HIR-591): every row is still stored, the copies marked.
    assert {r["id"] for r in conn.execute("SELECT id FROM job")} == {aws, sarl, board, other}
    marks = {r["id"]: r["duplicate_of"] for r in conn.execute("SELECT id, duplicate_of FROM job")}
    assert marks == {aws: None, sarl: aws, board: aws, other: None}
    assert conn.execute("SELECT count(*) FROM job_source WHERE job_id=?", (aws,)).fetchone()[0] == 3
    assert (
        conn.execute(
            "SELECT count(*) FROM job_source WHERE job_id IN (?,?)", (sarl, board)
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute("SELECT count(*) FROM skill_mention").fetchone()[0] == 0
    )  # kept row's reading only
    assert f"merged into #{aws}" in lines[0].line()


def test_openai_life_sciences_siblings_are_never_folded(conn):
    # HIR-877: the nine OpenAI life-science postings (3193 and 3920-3927) share one text.
    # The clean-up folded 3921-3927 into 3920; none of the nine may appear in either place.
    add_job(conn, "OpenAI", "Applied Scientist, Life Sciences", "2026-11-20T10:00:00Z")
    for i, s in enumerate(
        (
            "Protein Design",
            "Small Molecular Design",
            "Genomics",
            "Medicinal Chemistry",
            "Microbiology",
            "Molecular Biology",
            "Computational Chemistry",
            "Computational Biology",
        )
    ):
        add_job(
            conn,
            "OpenAI",
            f"Applied Scientist, Life Sciences - {s}",
            f"2026-11-2{1 + i // 4}T1{i % 4}:00:00Z",
        )
    assert merge_open_duplicates(conn, NOW) == []


def test_a_closed_copy_is_left_alone(conn):
    old = add_job(
        conn, "Acme", "AI Engineer", "2026-08-01T10:00:00Z", last_seen="2026-08-02T10:00:00Z"
    )
    new = add_job(conn, "ACME GmbH", "AI Engineer", "2026-11-30T10:00:00Z")
    assert merge_open_duplicates(conn, NOW) == []
    assert {r["id"] for r in conn.execute("SELECT id FROM job")} == {old, new}


def test_merge_duplicates_dry_run_changes_nothing(conn):
    add_job(conn, "Alexander Thamm", "AI Engineer", "2026-11-20T10:00:00Z")
    add_job(conn, "alexanderthamm", "AI Engineer", "2026-11-21T10:00:00Z")
    assert len(merge_open_duplicates(conn, NOW)) == 1
    conn.rollback()
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 2
    assert (
        conn.execute("SELECT count(*) FROM job WHERE duplicate_of IS NOT NULL").fetchone()[0] == 0
    )
    assert [r[0] for r in conn.execute("SELECT count(*) FROM job_source GROUP BY job_id")] == [1, 1]


def test_running_the_merge_twice_finds_nothing_the_second_time(conn):
    add_job(conn, "statworx GmbH", "AI Engineer", "2026-11-20T10:00:00Z")
    add_job(conn, "STATWORX", "AI Engineer", "2026-11-21T10:00:00Z")
    assert len(merge_open_duplicates(conn, NOW)) == 1
    conn.commit()
    assert merge_open_duplicates(conn, NOW) == []


# --- a retired copy shows nowhere and is matched by nothing (HIR-591) --------------------


def retire_a_copy(conn, copy_text=LONG):
    """Two open copies of one role under two names, folded: (kept, retired)."""
    kept = add_job(conn, "Alexander Thamm", "AI Engineer", "2026-11-20T10:00:00Z")
    copy = add_job(conn, "alexanderthamm", "AI Engineer", "2026-11-21T10:00:00Z", text=copy_text)
    conn.execute(
        "UPDATE job SET extracted_version='v1', family='ai-engineer' WHERE id IN (?,?)",
        (kept, copy),
    )
    conn.commit()
    return kept, copy


def test_a_retired_copy_is_in_no_count_no_list_and_not_public(conn):
    from app import queries as q

    kept, copy = retire_a_copy(conn)
    before = q.stats(conn, NOW, 0)
    windows = ("all", "30d", "open")
    listed = {
        w: {j["id"] for j in q.list_jobs(conn, q.Filters(window=w), NOW, limit=50)["jobs"]}
        for w in windows
    }
    assert all(copy in ids for ids in listed.values()) and q.is_public(conn, copy)

    merge_open_duplicates(conn, NOW)
    conn.commit()

    after = q.stats(conn, NOW, 0)
    assert (after["jobs"], after["open"]) == (before["jobs"] - 1, before["open"] - 1)
    for w in windows:
        ids = {j["id"] for j in q.list_jobs(conn, q.Filters(window=w), NOW, limit=50)["jobs"]}
        assert copy not in ids and ids == listed[w] - {copy}
    assert not q.is_public(conn, copy) and q.is_public(conn, kept)


def test_a_retired_copy_is_not_re_read_after_a_version_bump(conn):
    from app.pipeline import pending_jobs

    kept, copy = retire_a_copy(conn)
    assert {r["id"] for r in pending_jobs(conn, "v2", now=NOW)} == {kept, copy}
    merge_open_duplicates(conn, NOW)
    conn.commit()
    assert {r["id"] for r in pending_jobs(conn, "v2", now=NOW)} == {kept}


def test_a_new_posting_of_a_retired_copy_lands_on_the_kept_job(conn):
    from app.ingest import ingest_one
    from app.sources import Posting

    # The copy's text differs from the kept job's by one closing line, and the new posting is
    # word for word the copy: compared with both rows, the retired copy would be the closer
    # match, so only skipping retired rows sends it to the kept job.
    copy_text = LONG + " Apply by the end of the month through our careers page."
    kept, copy = retire_a_copy(conn, copy_text)
    assert [(l.keep, l.drop) for l in merge_open_duplicates(conn, NOW)] == [(kept, copy)]
    conn.commit()
    out = ingest_one(
        conn,
        Posting("paste", "", "", "alexanderthamm", "AI Engineer", None, copy_text),
        when=NOW,
        require_city=False,
    )
    assert out.job_id == kept
    assert (
        conn.execute("SELECT count(*) FROM job_source WHERE job_id=?", (copy,)).fetchone()[0] == 0
    )


def test_a_job_left_alone_is_neither_folded_nor_folded_into(conn):
    kept = add_job(conn, "statworx GmbH", "AI Engineer", "2026-11-20T10:00:00Z")
    held = add_job(conn, "STATWORX", "AI Engineer", "2026-11-21T10:00:00Z")
    later = add_job(conn, "statworx", "AI Engineer", "2026-11-22T10:00:00Z")

    lines = merge_open_duplicates(conn, NOW, frozenset({held}))

    assert [(l.keep, l.drop) for l in lines] == [(kept, later)]
    marks = {r["id"]: r["duplicate_of"] for r in conn.execute("SELECT id, duplicate_of FROM job")}
    assert marks == {kept: None, held: None, later: kept}


def test_the_hand_run_command_holds_back_the_same_jobs_as_the_script(conn, monkeypatch, capsys):
    """HIR-1177: `python -m app merge-duplicates --apply` called the clean-up with no hold-back
    list, so it folded the jobs the script holds back on purpose."""
    import argparse

    import app.__main__ as cli
    from app import repair
    from scripts.merge_duplicates import LEAVE_ALONE

    assert LEAVE_ALONE is repair.LEAVE_ALONE
    kept = add_job(conn, "statworx GmbH", "AI Engineer", "2026-11-20T10:00:00Z")
    held = add_job(conn, "STATWORX", "AI Engineer", "2026-11-21T10:00:00Z")
    conn.commit()
    monkeypatch.setattr(repair, "LEAVE_ALONE", frozenset({held}))
    monkeypatch.setattr(cli, "open_db", lambda: conn)

    cli.cmd_merge_duplicates(argparse.Namespace(apply=True))

    assert "0 duplicate job(s)" in capsys.readouterr().out
    marks = {r["id"]: r["duplicate_of"] for r in conn.execute("SELECT id, duplicate_of FROM job")}
    assert marks == {kept: None, held: None}


def test_the_wrong_folds_the_duplicate_rules_now_refuse_are_off_the_hold_back_list():
    """HIR-776: the title check refuses these pairs itself (tests/test_dedup.py, "titles that
    name different roles"), so the clean-up no longer has to hold them back by number."""
    from scripts.merge_duplicates import LEAVE_ALONE

    assert not {3001, 3169, 957, 3931, 1593, 4009} & LEAVE_ALONE
    assert not set(range(3920, 3928)) & LEAVE_ALONE


def test_the_script_still_holds_back_the_wrong_folds_the_rules_cannot_tell_apart():
    from scripts.merge_duplicates import LEAVE_ALONE

    assert {1246, 1247, 1353, 1680, 2033, 2075, 2742} <= LEAVE_ALONE
    # HIR-1090: dry run of 18 Dec folded the iOS posting into the Android one.
    assert 4361 in LEAVE_ALONE


# --- undoing a fold: the one-line undo shows an empty copy; only the backup restores it (HIR-899)

UNDO_TEXT = """Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back."""


def test_the_one_line_undo_brings_the_copy_back_empty(conn):
    """What the undo text says, measured: if a later change makes the one-line undo restore
    the copy, this fails and the undo text in every merge script must change with it."""
    from app.pipeline import pending_jobs

    kept = add_blank_job(conn, "https://x/1", "2026-11-04T10:00:00Z", company="Acme")
    copy = add_blank_job(conn, "https://x/2", "2026-11-05T10:00:00Z", company="Acme")
    add_mention(conn, copy, "python")
    conn.execute("UPDATE job SET extracted_version='v1' WHERE id IN (?,?)", (kept, copy))
    conn.commit()

    def holdings(job_id):
        return tuple(
            conn.execute(f"SELECT count(*) FROM {t} WHERE job_id=?", (job_id,)).fetchone()[0]
            for t in ("job_source", "job_place", "skill_mention")
        )

    assert holdings(copy) == (1, 1, 1)
    merge_jobs(conn, kept, copy, retire=True)
    conn.execute("UPDATE job SET duplicate_of = NULL WHERE id = ?", (copy,))
    conn.commit()

    assert holdings(copy) == (0, 0, 0)  # no link, no place, no skills
    assert conn.execute("SELECT extracted_version FROM job WHERE id=?", (copy,)).fetchone()[0]
    assert copy not in {r["id"] for r in pending_jobs(conn, "v1", now=NOW)}


def _flat(text):
    return " ".join(text.split())


def test_every_merge_undo_note_says_the_same():
    """Every place that tells someone how to undo a fold says it in the same words, and no
    script that folds jobs still says the one-line undo puts the copy back (HIR-899). The
    migration that added the column keeps its old note: an applied migration is pinned."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    folders = [
        p
        for p in (root / "scripts").glob("*.py")
        if "merge_jobs" in p.read_text() or "merge_open_duplicates" in p.read_text()
    ]
    assert len(folders) >= 5
    notes = folders + [
        root / "app" / "repair.py",
        root / "deploy" / "README.md",
        root / "decisions" / "2026-12-04-hir-591-duplicates-retired-not-deleted.md",
    ]
    for path in notes:
        assert _flat(UNDO_TEXT) in _flat(path.read_text()), path.name


# --- undoing one fold from the backup, without restoring the whole file (HIR-1194)


def _undo_one_fold_sql():
    """The block deploy/README.md tells a person to paste, as statements, comments dropped."""
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "deploy" / "README.md").read_text()
    block = text.split("-- undo-one-fold: start\n", 1)[1].split("-- undo-one-fold: end", 1)[0]
    return [s.strip() for s in block.split(";\n") if s.strip()]


def _undo_one_fold(conn, backup, copy, keep):
    for statement in _undo_one_fold_sql():
        conn.execute(statement, {"backup": str(backup), "copy": copy, "keep": keep})


def _fold_with_backup_before(conn, tmp_path, kept_has_facts=True):
    """A kept job and a copy with links, places, skills, page facts, full text, a screenshot
    and a dead-link check; the backup taken just before the fold, as the repair workflow does;
    then the fold. With kept_has_facts=False the kept job has no page facts of its own, so the
    fold moves the copy's onto it (HIR-1194 review)."""
    keep = add_blank_job(conn, "https://x/1", "2026-11-04T10:00:00Z", company="Acme")
    copy = add_blank_job(conn, "https://x/2", "2026-11-01T10:00:00Z", company="Acme")
    conn.execute(
        "INSERT INTO job_source (job_id, source, url, first_seen, last_seen)"
        " VALUES (?, 'url', 'https://x/3', '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z')",
        (copy,),
    )
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'Munich')", (copy,))
    # A place a repair took off each, on purpose; the copy's must come back to the copy.
    conn.execute(
        "INSERT INTO job_place_removed (job_id, place, removed_at, reason)"
        " VALUES (?, 'Remote (EU)', '2026-11-02T00:00:00Z', 'non-EU remote')",
        (copy,),
    )
    conn.execute(
        "INSERT INTO job_place_removed (job_id, place, removed_at, reason)"
        " VALUES (?, 'Hamburg', '2026-11-02T00:00:00Z', 'wrong city')",
        (keep,),
    )
    # The copy was seen later than the kept job: the fold stretches the kept job's date.
    conn.execute("UPDATE job SET last_seen = '2026-12-10T00:00:00Z' WHERE id = ?", (copy,))
    conn.execute(
        "UPDATE job_source SET last_seen = '2026-12-10T00:00:00Z' WHERE job_id = ?", (copy,)
    )
    add_mention(conn, keep, "python")
    add_mention(conn, copy, "python")
    add_mention(conn, copy, "rag")
    conn.execute(
        "INSERT INTO job_facts (job_id, facts_version, model, read_at, summary)"
        " VALUES (?, 'f1', 'm', '2026-11-02T00:00:00Z', 'the copy''s facts')",
        (copy,),
    )
    if kept_has_facts:
        conn.execute(
            "INSERT INTO job_facts (job_id, facts_version, model, read_at, summary)"
            " VALUES (?, 'f1', 'm', '2026-11-05T00:00:00Z', 'the kept job''s facts')",
            (keep,),
        )
    # Rows the kept job has none of, one per job: the fold moves the copy's onto it.
    conn.execute(
        "INSERT INTO full_text (job_id, summary, source, evidence, replaced_at)"
        " VALUES (?, 'the copy''s full text', 's', 'e', '2026-11-02T00:00:00Z')",
        (copy,),
    )
    conn.execute(
        "INSERT INTO screenshot (job_id, sha256, media_type, bytes)"
        " VALUES (?, 'copysha', 'image/png', x'00')",
        (copy,),
    )
    # The copy's link was found dead after it was last seen: it closes the copy, not the kept job.
    conn.execute(
        "INSERT INTO posting_check (job_id, url, checked_at, outcome, dead_at)"
        " VALUES (?, 'https://x/2', '2026-12-12T00:00:00Z', 'gone', '2026-12-12T00:00:00Z')",
        (copy,),
    )
    conn.execute("UPDATE job SET extracted_version='v1' WHERE id IN (?,?)", (keep, copy))
    conn.commit()
    backup = tmp_path / "backup.db"
    with sqlite3.connect(backup) as b:
        conn.backup(b)
    b.close()
    merge_jobs(conn, keep, copy, retire=True)
    conn.commit()
    return keep, copy, backup


def _holding(conn, job_id):
    return {
        "links": sorted(
            r[0] for r in conn.execute("SELECT url FROM job_source WHERE job_id=?", (job_id,))
        ),
        "places": sorted(
            r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id=?", (job_id,))
        ),
        "skills": sorted(
            r[0]
            for r in conn.execute("SELECT skill_id FROM skill_mention WHERE job_id=?", (job_id,))
        ),
        "removed places": sorted(
            r[0]
            for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id=?", (job_id,))
        ),
        "facts": [
            r[0] for r in conn.execute("SELECT summary FROM job_facts WHERE job_id=?", (job_id,))
        ],
        "full text": [
            r[0] for r in conn.execute("SELECT summary FROM full_text WHERE job_id=?", (job_id,))
        ],
        "screenshot": [
            r[0] for r in conn.execute("SELECT sha256 FROM screenshot WHERE job_id=?", (job_id,))
        ],
        "link check": [
            tuple(r)
            for r in conn.execute(
                "SELECT url, outcome, dead_at FROM posting_check WHERE job_id=?", (job_id,)
            )
        ],
        "row": tuple(
            conn.execute(
                "SELECT duplicate_of, first_seen, last_seen, extracted_version FROM job WHERE id=?",
                (job_id,),
            ).fetchone()
        ),
    }


@pytest.mark.parametrize("kept_has_facts", [True, False])
def test_the_guide_puts_one_folded_copy_back_as_it_was_and_keeps_later_accounts(
    conn, tmp_path, kept_has_facts
):
    keep, copy, backup = _fold_with_backup_before(conn, tmp_path, kept_has_facts)
    with sqlite3.connect(backup) as b:
        b.row_factory = sqlite3.Row
        before = {j: _holding(b, j) for j in (keep, copy)}
    b.close()
    assert _holding(conn, copy)["links"] == []  # the fold emptied it
    assert _holding(conn, keep)["row"][2] == "2026-12-10T00:00:00Z"  # and stretched the kept job
    assert _holding(conn, keep)["link check"]  # and moved the copy's dead-link check onto it

    # After the backup: a sign-up who saves the kept job, a new job from the poll, and a
    # fresh sighting on one of the copy's links (after the copy's 2026-12-12 dead-link check).
    user = conn.execute(
        "INSERT INTO user (email, created_at, last_seen_at)"
        " VALUES ('a@b.de', '2026-11-06', '2026-11-06')"
    ).lastrowid
    conn.execute(
        "INSERT INTO user_saved_job (user_id, job_id, saved_at)"
        " VALUES (?, ?, '2026-11-06T00:00:00Z')",
        (user, keep),
    )
    later = add_blank_job(conn, "https://x/9", "2026-11-06T10:00:00Z", company="Beta")
    resighted = "2026-12-15T00:00:00Z"
    conn.execute("UPDATE job_source SET last_seen = ? WHERE url = 'https://x/2'", (resighted,))
    conn.execute("UPDATE job SET last_seen = max(last_seen, ?) WHERE id = ?", (resighted, keep))
    conn.commit()

    _undo_one_fold(conn, backup, copy, keep)

    expected_copy = dict(before[copy])
    dup, first, _, ev = expected_copy["row"]
    expected_copy["row"] = (dup, first, resighted, ev)
    assert _holding(conn, keep) == before[keep]
    assert _holding(conn, copy) == expected_copy

    from app.invariants import window_misses_sightings
    from app.queries import open_clause

    clause, params = open_clause("2026-12-19T00:00:00Z")
    open_ids = {r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {clause}", params)}
    assert copy in open_ids
    assert window_misses_sightings(conn) == []

    assert (
        conn.execute("SELECT count(*) FROM user_saved_job WHERE user_id=?", (user,)).fetchone()[0]
        == 1
    )
    assert conn.execute("SELECT id FROM job WHERE id=?", (later,)).fetchone()
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert "bk" not in {r[1] for r in conn.execute("PRAGMA database_list")}


def test_the_guide_changes_nothing_when_the_ids_are_not_a_fold(conn, tmp_path):
    keep, copy, backup = _fold_with_backup_before(conn, tmp_path)
    _undo_one_fold(conn, backup, copy, keep)
    after_once = {j: _holding(conn, j) for j in (keep, copy)}

    for wrong in ((copy, keep), (keep, copy)):  # run twice, or the ids swapped
        with pytest.raises(sqlite3.IntegrityError, match="folded = 1"):
            _undo_one_fold(conn, backup, *wrong)
        conn.rollback()
        conn.execute("DETACH bk")

    assert {j: _holding(conn, j) for j in (keep, copy)} == after_once


@pytest.mark.parametrize("drop_is_older", [False, True])
def test_merge_jobs_marks_moved_sources_as_folded(conn, drop_is_older):
    """HIR-1111: job_source rows moved from a folded copy are marked folded=1 whether or
    not their ids are bumped, while the kept job's own sightings stay folded=0."""
    first = add_blank_job(conn, "https://x/first", "2026-11-01T10:00:00Z")
    second = add_blank_job(conn, "https://x/second", "2026-11-02T10:00:00Z")
    keep, drop = (second, first) if drop_is_older else (first, second)
    merge_jobs(conn, keep=keep, drop=drop, retire=True)
    by_url = dict(
        conn.execute("SELECT url, folded FROM job_source WHERE job_id = ?", (keep,)).fetchall()
    )
    keep_url = "https://x/second" if drop_is_older else "https://x/first"
    drop_url = "https://x/first" if drop_is_older else "https://x/second"
    assert by_url == {keep_url: 0, drop_url: 1}
