"""Tests for scripts/reparse_dropped_quotes_hir1144.py (HIR-1144, HIR-888)."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import db
from app.extract import extraction_input
from scripts import merge_reviewed, repair_guard, repair_report
from scripts import reparse_dropped_quotes_hir1144 as script


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(title: str, text: str) -> str:
    return hashlib.sha256(extraction_input(title, text).encode("utf-8")).hexdigest()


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
    extracted_version: str = "x2-v1",
    read_version: str = "x2-v1",
    seniority: str | None = "senior",
    seniority_basis: str | None = "stated",
    seniority_signal: str | None = "AI Engineer",
    degree: str | None = None,
    degree_requirement: str | None = None,
    degree_or_equivalent: int = 0,
    degree_signal: str | None = None,
    german: str | None = None,
    german_basis: str | None = None,
    german_signal: str | None = None,
):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, description_text,"
        " first_seen, last_seen, extracted_version, read_version,"
        " seniority, seniority_basis, seniority_signal,"
        " degree, degree_requirement, degree_or_equivalent, degree_signal,"
        " german, german_basis, german_signal)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            job_id,
            company,
            title,
            title.lower(),
            text,
            _ago(days_ago + 2),
            _ago(days_ago),
            extracted_version,
            read_version,
            seniority,
            seniority_basis,
            seniority_signal,
            degree,
            degree_requirement,
            degree_or_equivalent,
            degree_signal,
            german,
            german_basis,
            german_signal,
        ),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'greenhouse', ?, ?, ?, ?)",
        (
            job_id,
            f"gh-{job_id}",
            f"https://example.com/{job_id}",
            _ago(days_ago + 2),
            _ago(days_ago),
        ),
    )


def _insert_log(
    conn,
    *,
    job_id: int,
    raw_output: str,
    extractor_version: str = "x2-v1",
    sha: str,
):
    conn.execute(
        "INSERT INTO extraction_log (job_id, extractor_version, taxonomy_version, model,"
        " raw_output, usage, input_sha256) VALUES (?, ?, 42, 'claude-test', ?, '{}', ?)",
        (job_id, extractor_version, raw_output, sha),
    )


def _insert_skill(conn, job_id: int, skill_id: str = "python"):
    conn.execute(
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
        " taxonomy_version, extractor_version) VALUES (?, ?, 'required', 'Python', 42, 'x2-v1')",
        (job_id, skill_id),
    )


def test_repair_guard_and_destructive_sql_clean():
    assert repair_guard.check("reparse_dropped_quotes_hir1144.py") is None
    src = Path(script.__file__).read_text(encoding="utf-8")
    assert merge_reviewed.destructive_sql("scripts/reparse_dropped_quotes_hir1144.py", src) == []


def test_dry_run_and_apply_repair_only_dropped_degree_and_german(tmp_path):
    db_path = tmp_path / "radar.db"
    conn = _setup_db(db_path)

    # 3266-style: curly apostrophe degree with or_equivalent=True; existing german must stay untouched.
    t3266 = "Requirements: Bachelor\u2019s or Master\u2019s degree in Computer Science or equivalent experience."
    _insert_job(
        conn,
        job_id=3266,
        title="ML Engineer",
        text=t3266,
        german="nice_to_have",
        german_basis="stated",
        german_signal="German is a plus",
    )
    _insert_skill(conn, 3266, "python")
    _insert_log(
        conn,
        job_id=3266,
        raw_output=json.dumps(
            {
                "degree": "bachelor",
                "degree_requirement": "required",
                "degree_or_equivalent": True,
                "degree_signal": "Bachelor's or Master's degree in Computer Science",
                "german": "required",
                "german_basis": "stated",
                "german_signal": "Requirements",
            }
        ),
        sha=_sha("ML Engineer", t3266),
    )

    # 4526-style: markdown bold degree with or_equivalent=True.
    t4526 = (
        "Anforderungen: **Studium (B.Sc./M.Sc.)** in Informatik oder vergleichbare Qualifikation."
    )
    _insert_job(conn, job_id=4526, title="KI Entwickler", text=t4526)
    _insert_skill(conn, 4526, "pytorch")
    _insert_log(
        conn,
        job_id=4526,
        raw_output=json.dumps(
            {
                "degree": "bachelor",
                "degree_requirement": "required",
                "degree_or_equivalent": True,
                "degree_signal": "Studium (B.Sc./M.Sc.) in Informatik",
            }
        ),
        sha=_sha("KI Entwickler", t4526),
    )

    # 4624-style: double-quoted German enum values.
    t4624 = "Flie\u00dfende Deutschkenntnisse sind erforderlich."
    _insert_job(conn, job_id=4624, title="AI Scientist", text=t4624)
    _insert_log(
        conn,
        job_id=4624,
        raw_output=json.dumps(
            {
                "german": '"required"',
                "german_basis": '"stated"',
                "german_signal": "Flie\u00dfende Deutschkenntnisse sind erforderlich.",
            }
        ),
        sha=_sha("AI Scientist", t4624),
    )

    # Skipped: stale input_sha256.
    t_stale = "Requirements: Master\u2019s degree in CS."
    _insert_job(conn, job_id=9001, title="Stale Job", text=t_stale)
    _insert_log(
        conn,
        job_id=9001,
        raw_output=json.dumps(
            {
                "degree": "master",
                "degree_requirement": "required",
                "degree_or_equivalent": False,
                "degree_signal": "Master's degree in CS.",
            }
        ),
        sha="0" * 64,
    )

    # Skipped: mismatched read_version log.
    t_ver = "Requirements: Master\u2019s degree in CS."
    _insert_job(conn, job_id=9002, title="Version Job", text=t_ver, read_version="x2-new")
    _insert_log(
        conn,
        job_id=9002,
        extractor_version="x2-old",
        raw_output=json.dumps(
            {
                "degree": "master",
                "degree_requirement": "required",
                "degree_or_equivalent": False,
                "degree_signal": "Master's degree in CS.",
            }
        ),
        sha=_sha("Version Job", t_ver),
    )

    # Skipped: closed job.
    t_closed = "Requirements: Master\u2019s degree in CS."
    _insert_job(conn, job_id=9003, title="Closed Job", text=t_closed, days_ago=120)
    _insert_log(
        conn,
        job_id=9003,
        raw_output=json.dumps(
            {
                "degree": "master",
                "degree_requirement": "required",
                "degree_or_equivalent": False,
                "degree_signal": "Master's degree in CS.",
            }
        ),
        sha=_sha("Closed Job", t_closed),
    )

    # Skipped: malformed JSON.
    t_bad = "Requirements: Master\u2019s degree in CS."
    _insert_job(conn, job_id=9004, title="Bad JSON Job", text=t_bad)
    _insert_log(
        conn,
        job_id=9004,
        raw_output="{not valid json",
        sha=_sha("Bad JSON Job", t_bad),
    )

    # Skipped: non-dict JSON.
    t_list = "Requirements: Master\u2019s degree in CS."
    _insert_job(conn, job_id=9005, title="List JSON Job", text=t_list)
    _insert_log(
        conn,
        job_id=9005,
        raw_output="[]",
        sha=_sha("List JSON Job", t_list),
    )

    # Skipped: already populated degree and german.
    t_done = "Requirements: Bachelor\u2019s degree. German required."
    _insert_job(
        conn,
        job_id=9006,
        title="Already Done",
        text=t_done,
        degree="master",
        degree_requirement="required",
        degree_or_equivalent=0,
        degree_signal="old",
        german="required",
        german_basis="stated",
        german_signal="old",
    )
    _insert_log(
        conn,
        job_id=9006,
        raw_output=json.dumps(
            {
                "degree": "bachelor",
                "degree_requirement": "nice_to_have",
                "degree_or_equivalent": True,
                "degree_signal": "Bachelor's degree.",
            }
        ),
        sha=_sha("Already Done", t_done),
    )

    conn.commit()
    conn.close()

    # Dry run must leave DB bytes completely unchanged.
    before_bytes = db_path.read_bytes()
    assert script.main(["--db", str(db_path)]) == 0
    assert db_path.read_bytes() == before_bytes

    # Apply run.
    ro = db.connect_readonly(db_path)
    lines, stats = script.repair(
        ro, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), apply=False
    )
    ro.close()
    assert len(lines) <= repair_report.MAX_LINES
    assert stats == {
        "candidates": 7,
        "degree_repaired": 2,
        "german_repaired": 1,
        "skipped_no_log": 1,
        "skipped_stale_hash": 1,
        "skipped_bad_log": 2,
        "rows_deleted": 0,
    }

    assert script.main(["--db", str(db_path), "--apply"]) == 0

    check = db.connect_readonly(db_path)
    try:
        assert check.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 9

        r3266 = check.execute("SELECT * FROM job WHERE id = 3266").fetchone()
        assert (
            r3266["degree"],
            r3266["degree_requirement"],
            r3266["degree_or_equivalent"],
            r3266["degree_signal"],
        ) == ("bachelor", "required", 1, "Bachelor's or Master's degree in Computer Science")
        # Already-populated German, seniority, versions, and skills stay untouched.
        assert (r3266["german"], r3266["german_basis"], r3266["german_signal"]) == (
            "nice_to_have",
            "stated",
            "German is a plus",
        )
        assert (r3266["seniority"], r3266["extracted_version"], r3266["read_version"]) == (
            "senior",
            "x2-v1",
            "x2-v1",
        )
        assert (
            check.execute("SELECT skill_id FROM skill_mention WHERE job_id = 3266").fetchall()[0][
                "skill_id"
            ]
            == "python"
        )

        r4526 = check.execute("SELECT * FROM job WHERE id = 4526").fetchone()
        assert (
            r4526["degree"],
            r4526["degree_requirement"],
            r4526["degree_or_equivalent"],
            r4526["degree_signal"],
        ) == ("bachelor", "required", 1, "Studium (B.Sc./M.Sc.) in Informatik")
        assert r4526["german"] is None

        r4624 = check.execute("SELECT * FROM job WHERE id = 4624").fetchone()
        assert (r4624["german"], r4624["german_basis"], r4624["german_signal"]) == (
            "required",
            "stated",
            "Flie\u00dfende Deutschkenntnisse sind erforderlich.",
        )
        assert r4624["degree"] is None

        for skipped_id in (9001, 9002, 9003, 9004, 9005):
            r = check.execute(
                "SELECT degree, german FROM job WHERE id = ?", (skipped_id,)
            ).fetchone()
            assert (r["degree"], r["german"]) == (None, None)

        r9006 = check.execute(
            "SELECT degree, german, degree_signal FROM job WHERE id = 9006"
        ).fetchone()
        assert (r9006["degree"], r9006["german"], r9006["degree_signal"]) == (
            "master",
            "required",
            "old",
        )

        # Second run is a clean no-op.
        _, stats2 = script.repair(
            check, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), apply=False
        )
        assert stats2["degree_repaired"] == 0
        assert stats2["german_repaired"] == 0
    finally:
        check.close()


def test_parse_raw_output_rejects_non_utf8_bytes(tmp_path):
    assert script._parse_raw_output(b"\xff\xfe") is None  # type: ignore[arg-type]
    assert script._parse_raw_output(b'{"degree": "master"}') is None  # type: ignore[arg-type]

    db_path = tmp_path / "blob.db"
    conn = _setup_db(db_path)
    text = "Requirements: Master\u2019s degree in CS."
    _insert_job(conn, job_id=9100, title="Blob Job", text=text)
    _insert_log(conn, job_id=9100, raw_output=b"\xff\xfe", sha=_sha("Blob Job", text))  # type: ignore[arg-type]
    conn.commit()
    try:
        _, stats = script.repair(
            conn, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), apply=False
        )
        assert stats["skipped_bad_log"] == 1
        assert stats["degree_repaired"] == 0
    finally:
        conn.close()
