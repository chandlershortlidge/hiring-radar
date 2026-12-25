"""Tests for scripts/count_thin_jobs_hir667.py (HIR-667, HIR-502)."""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import db
from app.queries import LEGACY_VERSION, MIN_TEXT_CHARS
from scripts import count_thin_jobs_hir667 as script
from scripts import repair_guard


def _ts(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _setup_db(path: Path):
    conn = db.connect(path)
    db.migrate(conn)
    return conn


def _insert_job(
    conn,
    *,
    job_id: int,
    company: str = "Acme AI",
    title: str = "AI Engineer",
    text: str,
    days_ago: int = 1,
    last_seen_days_ago: int | None = None,
    extracted_version: str | None = "x2-v1",
    read_version: str | None = None,
    url: str | None = "https://boards.greenhouse.io/acme/jobs/1",
    source: str = "greenhouse",
    extra_sources: list[tuple[str, str | None, int]] | None = None,
    places: list[str] | None = None,
    required_skills: int = 0,
    nice_skills: int = 0,
    duplicate_of: int | None = None,
):
    first_seen = _ts(days_ago)
    last_seen = _ts(days_ago if last_seen_days_ago is None else last_seen_days_ago)
    conn.execute(
        """
        INSERT INTO job (id, company, title, description_text, first_seen, last_seen,
                         extracted_version, read_version, duplicate_of)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            company,
            title,
            text,
            first_seen,
            last_seen,
            extracted_version,
            read_version,
            duplicate_of,
        ),
    )
    conn.execute(
        """
        INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (job_id, source, f"s-{job_id}", url, first_seen, last_seen),
    )
    for idx, (src, src_url, src_days_ago) in enumerate(extra_sources or []):
        ts = _ts(src_days_ago)
        conn.execute(
            """
            INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (job_id, src, f"s-{job_id}-x{idx}", src_url, ts, ts),
        )
    for place in places or []:
        conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place))
    for idx in range(required_skills):
        conn.execute(
            """
            INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,
                                       taxonomy_version, extractor_version)
            VALUES (?, ?, 'required', 'req', 14, 'x2-v1')
            """,
            (job_id, f"req-{idx}"),
        )
    for idx in range(nice_skills):
        conn.execute(
            """
            INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,
                                       taxonomy_version, extractor_version)
            VALUES (?, ?, 'nice_to_have', 'nice', 14, 'x2-v1')
            """,
            (job_id, f"nice-{idx}"),
        )


def test_repair_guard_allows_script():
    assert repair_guard.check("count_thin_jobs_hir667.py") is None


def test_site_and_jobleads_matching():
    assert script._is_jobleads(script._site("https://www.jobleads.com/job/123", "jsearch"))
    assert script._is_jobleads(script._site("https://de.jobleads.com/job/123", "jsearch"))
    assert not script._is_jobleads(script._site("https://notjobleads.com/job/123", "jsearch"))
    assert not script._is_jobleads(script._site("https://fake-jobleads.com/job/123", "jsearch"))
    assert script._site(None, "greenhouse") == "greenhouse"
    assert script._site(None, None) == "(no source)"
    assert script._site("http://[invalid", "jsearch") == "jsearch"


def test_analyze_and_format_report(tmp_path: Path):
    db_path = tmp_path / "test.db"
    conn = _setup_db(db_path)

    # 1: JobLeads short summary (0 skills, <=700 chars, is_summary=True), Austin, 2d ago
    summary_text = (
        "The team builds cloud data pipelines and ships distributed ML systems for retail "
        "forecasting across North America and Europe."
    )
    _insert_job(
        conn,
        job_id=1,
        title="ML Engineer",
        text=summary_text,
        days_ago=2,
        last_seen_days_ago=0,
        url="https://www.jobleads.com/job/1",
        source="jsearch",
        places=["Austin"],
        required_skills=0,
        nice_skills=0,
    )

    # 2: Earlier paste sighting with url=NULL, later de.jobleads.com sighting; queued for
    #    re-read (extracted_version=NULL, read_version set) so _READ_NOT_LEGACY keeps it.
    _insert_job(
        conn,
        job_id=2,
        text="x" * 900,
        days_ago=10,
        last_seen_days_ago=0,
        extracted_version=None,
        read_version="x2-v1",
        url=None,
        source="paste",
        extra_sources=[("jsearch", "https://de.jobleads.com/job/2", 9)],
        places=["Austin"],
        required_skills=2,
        nice_skills=0,
    )

    # 3: Other source tiny fragment (0 req, 3 nice = thin req, NOT thin total), Chicago, 20d ago
    _insert_job(
        conn,
        job_id=3,
        text=("- Required: Python " + "x" * MIN_TEXT_CHARS)[: MIN_TEXT_CHARS - 10],
        days_ago=20,
        last_seen_days_ago=0,
        url="https://jobs.lever.co/acme/3",
        source="lever",
        places=["Chicago"],
        required_skills=0,
        nice_skills=3,
    )

    # 4: Other source full text (3 required = NOT thin, NOT zero), Chicago, 3d ago
    _insert_job(
        conn,
        job_id=4,
        text="x" * 1800,
        days_ago=3,
        last_seen_days_ago=0,
        url="https://boards.greenhouse.io/acme/4",
        source="greenhouse",
        places=["Chicago"],
        required_skills=3,
        nice_skills=1,
    )

    # 5: Excluded — unread
    _insert_job(
        conn,
        job_id=5,
        text="short",
        days_ago=1,
        extracted_version=None,
        read_version=None,
        places=["Austin"],
    )
    # 6: Excluded — legacy (via read_version even with non-legacy extracted_version)
    _insert_job(
        conn,
        job_id=6,
        text="short",
        days_ago=1,
        extracted_version="x2-v1",
        read_version=LEGACY_VERSION,
        places=["Austin"],
    )
    # 7: Excluded — stale/closed (last_seen > 14d ago)
    _insert_job(
        conn,
        job_id=7,
        text="short",
        days_ago=30,
        last_seen_days_ago=20,
        places=["Austin"],
    )
    # 8: Excluded — duplicate
    _insert_job(
        conn,
        job_id=8,
        text="short",
        days_ago=1,
        duplicate_of=4,
        places=["Austin"],
    )
    # 9: JobLeads lookalike domain, NOT jobleads (0 skills, >=1500 chars), Berlin, 5d ago
    _insert_job(
        conn,
        job_id=9,
        text="x" * 1600,
        days_ago=5,
        last_seen_days_ago=0,
        url="https://fakejobleads.com/job/9",
        source="jsearch",
        places=["Berlin"],
        required_skills=0,
        nice_skills=0,
    )

    conn.commit()
    conn.close()

    ro = db.connect_readonly(db_path)
    try:
        stats = script.analyze(ro, _ts(0))
    finally:
        ro.close()

    assert stats["total_open_read"] == 5  # jobs 1, 2, 3, 4, 9
    assert stats["thin_total"] == 4  # jobs 1, 2, 3, 9 (<=2 required)
    assert stats["thin_total_skills"] == 3  # jobs 1, 2, 9 (<=2 total; job 3 has 3 nice)
    assert stats["zero_total"] == 2  # jobs 1, 9
    assert stats["thin_under_thin_chars"] == 3  # jobs 1, 2, 3
    assert stats["thin_under_summary_max"] == 2  # jobs 1, 3
    assert stats["thin_is_summary"] == 1  # job 1

    assert stats["windows"]["all"] == {"jl_n": 2, "jl_zero": 1, "other_n": 3, "other_zero": 1}
    assert stats["windows"]["14d"] == {"jl_n": 2, "jl_zero": 1, "other_n": 2, "other_zero": 1}
    assert stats["windows"]["7d"] == {"jl_n": 1, "jl_zero": 1, "other_n": 2, "other_zero": 1}

    assert stats["city_all"]["Austin"] == [1, 2]
    assert stats["city_all"]["Chicago"] == [0, 2]
    assert stats["city_all"]["Berlin"] == [1, 1]

    report = script.format_report(stats)
    assert "open_read_jobs: 5" in report
    assert "thin_jobs (0-2 required skills): 4 (80.0% of open read)" in report
    assert "thin_total_skills (0-2 total skills): 3 (60.0% of open read)" in report
    assert "zero_skill_jobs (0 total skills): 2 (40.0% of open read)" in report
    assert "jobleads=1/2 (50.0%)" in report
    assert "Austin" in report and "[FLAG >=10%]" in report
    assert "Chicago" in report
    assert "fakejobleads.com" in report


def test_main_defaults_and_read_only(tmp_path: Path, monkeypatch, capsys):
    db_path = tmp_path / "ro #1.db"
    conn = _setup_db(db_path)
    _insert_job(conn, job_id=10, text="Python engineering role.", days_ago=1, required_skills=0)
    conn.commit()
    conn.close()

    # Without HIRING_RADAR_DB set, main() falls back to DEFAULT_DB_PATH.
    monkeypatch.delenv("HIRING_RADAR_DB", raising=False)
    monkeypatch.setattr(script, "DEFAULT_DB_PATH", db_path)
    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "open_read_jobs: 1" in out

    # Confirm read-only connection rejects writes even with URI-special chars in filename.
    ro = db.connect_readonly(db_path)
    try:
        try:
            ro.execute("UPDATE job SET title = 'changed' WHERE id = 10")
            raise AssertionError("expected OperationalError on read-only connection")
        except sqlite3.OperationalError:
            pass
    finally:
        ro.close()

    assert script.main(["--apply"]) == 0
    assert "read-only; nothing to apply." in capsys.readouterr().out
