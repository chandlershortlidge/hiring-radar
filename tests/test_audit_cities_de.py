"""Unit tests for scripts/audit_cities_de.py."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from app import db
from scripts import audit_cities_de as audit
from scripts import repair_guard, repair_report

NOW = "2026-12-28T12:00:00Z"
RECENT = "2026-12-27T12:00:00Z"
OLD = "2026-10-01T12:00:00Z"


def _insert_job(
    conn: sqlite3.Connection,
    *,
    job_id: int,
    company: str = "Acme AI",
    title: str = "AI Engineer",
    city: str | None = "Berlin",
    description_text: str = "Build systems in Python.",
    first_seen: str = RECENT,
    last_seen: str = RECENT,
    family: str | None = "ai-engineer",
    read_version: str | None = "v10",
    extracted_version: str | None = "v10",
    duplicate_of: int | None = None,
    places: list[str] | None = None,
    source: str = "url",
) -> None:
    conn.execute(
        """
        INSERT INTO job (
            id, company, title, title_key, city, location_raw, description_text,
            first_seen, last_seen, created_at, family, read_version, extracted_version,
            duplicate_of
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            company,
            title,
            title.lower(),
            city,
            city,
            description_text,
            first_seen,
            last_seen,
            first_seen,
            family,
            read_version,
            extracted_version,
            duplicate_of,
        ),
    )
    for place in places if places is not None else ([city] if city else []):
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
        )
    conn.execute(
        """
        INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            source,
            f"src-{job_id}",
            f"https://example.com/jobs/{job_id}",
            first_seen,
            last_seen,
        ),
    )


def _seed_db(conn: sqlite3.Connection) -> None:
    db.migrate(conn)

    # --- HIR-351 cities: Austin, Boston, London, Amsterdam ---
    # 101: Austin + London (multi-city, open, v10)
    _insert_job(
        conn,
        job_id=101,
        title="AI Engineer",
        city="Austin",
        places=["Austin", "London"],
        extracted_version="v10",
        read_version="v10",
        last_seen=RECENT,
    )
    # 102: Boston (open, v10)
    _insert_job(
        conn,
        job_id=102,
        title="ML Engineer",
        city="Boston",
        family="ml-engineer",
        extracted_version="v10",
        read_version="v9",  # differs from extracted_version
        last_seen=RECENT,
    )
    # 103: Amsterdam (closed, v9)
    _insert_job(
        conn,
        job_id=103,
        title="Research Engineer",
        city="Amsterdam",
        family="research",
        extracted_version="v9",
        read_version="v9",
        first_seen=OLD,
        last_seen=OLD,
    )
    # 104: Retired duplicate in London (must never count)
    _insert_job(
        conn,
        job_id=104,
        title="Dup AI Engineer",
        city="London",
        extracted_version="v10",
        duplicate_of=101,
    )

    # --- HIR-360 cities: Seattle, Los Angeles, Chicago, San Jose ---
    _insert_job(
        conn,
        job_id=201,
        title="Seattle ML Engineer",  # has 'etl' inside Seattle? No, verifies no false DE match
        city="Seattle",
        family="ml-engineer",
        extracted_version="v10",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=202,
        title="AI Platform Engineer",
        city="Los Angeles",
        family="ml-platform",
        extracted_version="legacy",
        read_version="legacy",
        first_seen=OLD,
        last_seen=OLD,
    )
    _insert_job(
        conn,
        job_id=203,
        title="Applied AI Engineer",
        city="Chicago",
        family="ai-engineer",
        extracted_version=None,
        read_version=None,
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=204,
        title="AI Systems Engineer",
        city="San Jose",
        family="ai-engineer",
        extracted_version="v10",
        last_seen=RECENT,
    )

    # --- Cross-city job in Berlin (for global >=3 test) ---
    _insert_job(
        conn,
        job_id=301,
        title="AI Engineer Berlin",
        city="Berlin",
        family="ai-engineer",
        extracted_version="v10",
        last_seen=RECENT,
    )

    # Proposed skills:
    # - "dbt": 3 distinct live jobs in HIR-351 (101 [Austin+London], 102 [Boston], 103 [Amsterdam])
    #          plus duplicate mention on 101, plus retired job 104
    # - "only-two": only 2 jobs in HIR-351 -> excluded by >= 3
    # - "accepted-skill": 3 jobs but accepted -> excluded
    # - "triton": 3 distinct jobs in HIR-360 (201 Seattle, 202 LA [closed], 204 San Jose)
    # - "cross-city-tool": 1 in Berlin (301), 1 in Austin (101), 1 in Seattle (201) ->
    #                      not >= 3 in HIR-351 or HIR-360, YES >= 3 in Global!
    conn.executemany(
        """
        INSERT INTO proposed_skill (job_id, label, raw_text, status, resolved_skill_id)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (101, "  dbt ", "dbt", "pending", None),
            (101, "DBT", "DBT", "pending", None),  # duplicate mention on same job
            (102, "dbt", "dbt", "pending", None),
            (103, "Dbt", "Dbt", "pending", None),
            (104, "dbt", "dbt", "pending", None),  # retired dup, ignored
            (101, "only-two", "only-two", "pending", None),
            (102, "only-two", "only-two", "pending", None),
            (101, "accepted-skill", "accepted", "accepted", "python"),
            (102, "accepted-skill", "accepted", "accepted", "python"),
            (103, "accepted-skill", "accepted", "accepted", "python"),
            (201, "Triton", "Triton", "pending", None),
            (202, "triton", "triton", "pending", None),
            (204, "TRITON", "TRITON", "pending", None),
            (301, "Cross-City-Tool", "Cross-City-Tool", "pending", None),
            (101, "cross-city-tool", "cross-city-tool", "pending", None),
            (201, "cross-city-tool", "cross-city-tool", "pending", None),
        ],
    )

    # --- HIR-399: Data Engineer candidate jobs (included + excluded) ---
    _insert_job(
        conn,
        job_id=401,
        title="Senior Data Engineer",
        city="Berlin",
        family="software-engineer",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=402,
        title="Analytics Engineer",
        city="London",
        family="data-scientist",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=403,
        title="Senior ETL Developer",
        city="Munich",
        family="non-ai-other",
        first_seen=OLD,
        last_seen=OLD,
    )
    _insert_job(
        conn,
        job_id=404,
        title="Data Pipeline Engineer",
        city="Austin",
        family="ml-platform",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=405,
        title="Data Platform Engineer",
        city="Seattle",
        family="ml-platform",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=406,
        title="Dateningenieur (m/w/d)",
        city="Berlin",
        family="non-ai-other",
        last_seen=RECENT,
    )
    # Exclusions: must NOT match HIR-399
    _insert_job(
        conn,
        job_id=410,
        title="Senior Data Analyst (ETL)",
        city="Berlin",
        family="data-scientist",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=411,
        title="Data Scientist / Data Engineer",
        city="London",
        family="data-scientist",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=412,
        title="BI Analyst - ETL",
        city="Chicago",
        family="non-ai-other",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=413,
        title="Pre-Sales Data Engineer",
        city="Austin",
        family="non-ai-other",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=414,
        title="Sales Analytics Engineer",
        city="Boston",
        family="non-ai-other",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=415,
        title="Settled Backend Engineer",
        city="Berlin",
        family="software-engineer",
        last_seen=RECENT,
    )

    # dropped_posting: 1 recent, 1 old
    conn.executemany(
        """
        INSERT INTO dropped_posting (source, source_job_id, extractor_version, dropped_at)
        VALUES (?, ?, ?, ?)
        """,
        [
            ("greenhouse", "gh-recent", "v10", RECENT),
            ("lever", "lv-old", "v9", OLD),
        ],
    )

    # url_check with reason='title_filter'
    conn.executemany(
        """
        INSERT INTO url_check (url, checked_at, verdict, feed_had_it, diagnosis, reason, reason_detail)
        VALUES (?, ?, 'not_found', 0, ?, ?, ?)
        """,
        [
            (
                "https://careers.sales-co.example/jobs/senior-data-engineer",
                RECENT,
                "Rejected by title filter",
                "title_filter",
                "Senior Data Engineer",
            ),
            (
                "https://example.com/jobs/analytics-engineer",
                OLD,
                "Analytics Engineer",
                "title_filter",
                None,
            ),
            (
                "https://example.com/jobs/product-manager",
                RECENT,
                "Product Manager",
                "title_filter",
                None,
            ),
            (
                "https://example.com/jobs/data-analyst-etl",
                RECENT,
                "Data Analyst (ETL)",
                "title_filter",
                None,
            ),
            (
                "https://example.com/jobs/data-engineer-loc",
                RECENT,
                "Data Engineer",
                "location_filter",
                None,
            ),
        ],
    )
    conn.commit()


def test_is_de_candidate_pattern_inclusions_and_exclusions() -> None:
    positives = [
        "Data Engineer",
        "Senior Data Engineer (m/w/d)",
        "Staff Data-Engineer",
        "Analytics Engineer",
        "Senior Analytics Engineer",
        "ETL Developer",
        "SQL / ETL Engineer",
        "Data Pipeline Engineer",
        "Lead Data Platform Engineer",
        "Dateningenieur",
        "Dateningenieurin (m/w/d)",
    ]
    for title in positives:
        assert audit.is_de_candidate(title), f"expected match for {title!r}"

    negatives = [
        "",
        None,
        "Data Analyst",
        "Senior Data Analyst (ETL)",
        "Data Scientist",
        "Data Scientist & Data Engineer",
        "BI Analyst",
        "BI Analyst - ETL",
        "Sales Data Engineer",
        "Pre-Sales Data Engineer",
        "Presales Analytics Engineer",
        "Seattle ML Engineer",
        "Settled Platform Engineer",
        "Software Engineer",
    ]
    for title in negatives:
        assert not audit.is_de_candidate(title), f"expected exclusion for {title!r}"


def test_run_audit_conn_covers_all_five_sections() -> None:
    conn = db.connect(":memory:")
    try:
        _seed_db(conn)
        lines = audit.run_audit_conn(conn, now=NOW)
    finally:
        conn.close()

    output = "\n".join(lines)
    assert len(lines) <= 280

    # Section 1: job counts & extractor_version
    assert "=== JOB COUNTS BY STATUS & EXTRACTOR_VERSION ===" in output
    # 21 total rows: 20 live (101-103, 201-204, 301, 401-406, 410-415), 1 retired (104)
    # Closed live jobs: 103, 202, 403 -> 3 closed, 17 open
    assert "live_jobs=20 (open=17, closed=3) | retired_duplicates=1" in output
    assert "read_version: null=1 legacy=1 other=18 (differs_from_extracted=1)" in output
    assert "- v10: total=17 open=16 closed=1" in output
    assert "- (null): total=1 open=1 closed=0" in output
    assert "- legacy: total=1 open=0 closed=1" in output
    assert "- v9: total=1 open=0 closed=1" in output

    # Section 2: HIR-351
    assert "=== HIR-351: PROPOSED SKILLS (Austin, Boston, London, Amsterdam) ===" in output
    assert "- dbt: jobs=3 open=2 (Amsterdam=1, Austin=1, Boston=1, London=1)" in output
    hir351_block = output.split("=== HIR-351:")[1].split("=== HIR-360:")[0]
    assert "only-two" not in hir351_block
    assert "accepted-skill" not in hir351_block
    assert "triton" not in hir351_block
    assert "cross-city-tool" not in hir351_block

    # Section 3: HIR-360
    assert "=== HIR-360: PROPOSED SKILLS (Seattle, Los Angeles, Chicago, San Jose) ===" in output
    assert "- triton: jobs=3 open=2 (Los Angeles=1, San Jose=1, Seattle=1)" in output
    hir360_block = output.split("=== HIR-360:")[1].split("=== GLOBAL TOP 40")[0]
    assert "dbt" not in hir360_block
    assert "cross-city-tool" not in hir360_block

    # Section 4: Global top 40
    assert "=== GLOBAL TOP 40 PENDING PROPOSED SKILLS (>= 3 jobs) ===" in output
    global_block = output.split("=== GLOBAL TOP 40")[1].split("=== HIR-399:")[0]
    assert "pending_labels_total=4 pending_labels_ge3=3 showing=3" in global_block
    assert "- cross-city-tool: jobs=3 open=3 (ai-engineer=2, ml-engineer=1)" in global_block
    assert "- dbt: jobs=3 open=2 " in global_block
    assert "- triton: jobs=3 open=2 " in global_block
    assert "only-two" not in global_block

    # Section 5: HIR-399
    assert "=== HIR-399: DATA ENGINEER CANDIDATE JOBS ===" in output
    hir399_block = output.split("=== HIR-399:")[1]
    assert "matched_stored_jobs=6 (open=5, closed=1)" in hir399_block
    assert "- family=ml-platform: total=2 open=2 closed=0" in hir399_block
    assert "- family=non-ai-other: total=2 open=1 closed=1" in hir399_block
    assert "- family=data-scientist: total=1 open=1 closed=0" in hir399_block
    assert "- family=software-engineer: total=1 open=1 closed=0" in hir399_block
    for jid in (401, 402, 403, 404, 405, 406):
        assert f"id={jid} " in hir399_block
    for excluded_id in (201, 410, 411, 412, 413, 414, 415):
        assert f"id={excluded_id} " not in hir399_block
    assert "dropped_posting: total=2 last_30d=1 " in hir399_block
    assert "url_check(title_filter): total=4 last_30d=3 de_matches=2 (last_30d=1)" in hir399_block


def test_worst_case_output_stays_compact_and_safe_for_repair_report() -> None:
    conn = db.connect(":memory:")
    try:
        db.migrate(conn)
        # 35 distinct extractor versions (> MAX_VERSION_ROWS=25)
        for i in range(35):
            _insert_job(
                conn,
                job_id=1000 + i,
                title=f"AI Engineer `{i}`",
                city="Berlin",
                extracted_version=f"v{i:03d}",
                last_seen=RECENT,
            )

        # 3 jobs per HIR-351 city and 3 jobs per HIR-360 city, each with 50 pending skills
        hir351_ids = [2001, 2002, 2003]
        for jid, city in zip(hir351_ids, ("Austin", "Boston", "London"), strict=True):
            _insert_job(conn, job_id=jid, city=city, title=f"ML Engineer {city}")
        hir360_ids = [3001, 3002, 3003]
        for jid, city in zip(hir360_ids, ("Seattle", "Los Angeles", "Chicago"), strict=True):
            _insert_job(conn, job_id=jid, city=city, title=f"ML Engineer {city}")

        proposed_rows = []
        for s in range(50):
            for jid in hir351_ids:
                proposed_rows.append((jid, f"skill351_{s:02d}", "raw", "pending", None))
            for jid in hir360_ids:
                proposed_rows.append((jid, f"skill360_{s:02d}", "raw", "pending", None))
        conn.executemany(
            "INSERT INTO proposed_skill (job_id, label, raw_text, status, resolved_skill_id) "
            "VALUES (?, ?, ?, ?, ?)",
            proposed_rows,
        )

        # 25 matching Data Engineer jobs (> DE_SAMPLE_LIMIT=15) with backticks & newlines
        for i in range(25):
            _insert_job(
                conn,
                job_id=4000 + i,
                title=f"Senior Data Engineer ```{i}```\nTeam {i}",
                city="Berlin",
                family="software-engineer",
                last_seen=RECENT,
            )
        conn.commit()
        lines = audit.run_audit_conn(conn, now=NOW)
    finally:
        conn.close()

    output = "\n".join(lines)
    split_lines = output.splitlines()
    assert len(split_lines) <= 280
    assert len(split_lines) < repair_report.MAX_LINES - 60
    assert "```" not in output

    rendered = repair_report.comment(
        "audit_cities_de.py",
        "dry",
        0,
        output,
        "https://github.com/chandlershortlidge/hiring-radar/actions/runs/1",
    )
    for header in (
        "=== JOB COUNTS BY STATUS & EXTRACTOR_VERSION ===",
        "=== HIR-351: PROPOSED SKILLS (Austin, Boston, London, Amsterdam) ===",
        "=== HIR-360: PROPOSED SKILLS (Seattle, Los Angeles, Chicago, San Jose) ===",
        "=== GLOBAL TOP 40 PENDING PROPOSED SKILLS (>= 3 jobs) ===",
        "=== HIR-399: DATA ENGINEER CANDIDATE JOBS ===",
    ):
        assert header in rendered


def test_repair_guard_allows_audit_script() -> None:
    assert repair_guard.check("audit_cities_de.py") is None


def test_main_readonly_db_flag_env_and_apply_noop(tmp_path: Path, monkeypatch, capsys) -> None:
    db_path = tmp_path / "audit.db"
    conn = db.connect(db_path, setup_wal=False)
    try:
        _seed_db(conn)
    finally:
        conn.close()

    before_sha = hashlib.sha256(db_path.read_bytes()).hexdigest()

    # Run via --db
    assert audit.main(["--db", str(db_path)]) == 0
    out = capsys.readouterr().out
    assert "=== JOB COUNTS BY STATUS & EXTRACTOR_VERSION ===" in out
    assert "=== HIR-351: PROPOSED SKILLS" in out
    assert "=== HIR-360: PROPOSED SKILLS" in out
    assert "=== GLOBAL TOP 40 PENDING PROPOSED SKILLS" in out
    assert "=== HIR-399: DATA ENGINEER CANDIDATE JOBS ===" in out
    assert len(out.splitlines()) <= 280

    # Run via HIRING_RADAR_DB env var (repair.yml convention)
    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    assert audit.main([]) == 0
    env_out = capsys.readouterr().out
    assert "=== HIR-399: DATA ENGINEER CANDIDATE JOBS ===" in env_out

    # --apply must be a strict no-op (with or without --db)
    assert audit.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out
    assert audit.main(["--db", str(db_path), "--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out

    # File bytes must be completely unchanged
    after_sha = hashlib.sha256(db_path.read_bytes()).hexdigest()
    assert after_sha == before_sha

    # Missing database returns exit code 2
    assert audit.main(["--db", str(tmp_path / "missing.db")]) == 2
    assert "no database at" in capsys.readouterr().out
