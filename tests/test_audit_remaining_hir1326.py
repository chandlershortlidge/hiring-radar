"""Unit tests for scripts/audit_remaining_hir1326.py."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from app import db, geo
from scripts import audit_remaining_hir1326 as audit
from scripts import repair_guard, repair_report

NOW = "2026-12-28T09:00:00Z"
RECENT = "2026-12-27T12:00:00Z"
OLD = "2026-10-01T12:00:00Z"


def _insert_job(
    conn: sqlite3.Connection,
    *,
    job_id: int,
    company: str | None = "Acme AI",
    title: str = "AI Engineer",
    city: str | None = "Berlin",
    location_raw: str | None = "Berlin",
    description_text: str = "Build LLM systems in Python.",
    first_seen: str = RECENT,
    last_seen: str = RECENT,
    family: str = "ai-engineer",
    read_version: str | None = None,
    extracted_version: str | None = None,
    duplicate_of: int | None = None,
    places: list[str] | None = None,
    source: str = "url",
    url: str | None = None,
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
            location_raw,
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
            url or f"https://example.com/jobs/{job_id}",
            first_seen,
            last_seen,
        ),
    )


def _seed_db(conn: sqlite3.Connection) -> None:
    db.migrate(conn)

    # HIR-1326: target ids 95, 705, 706 + extra blank company + retired duplicate blank company
    _insert_job(
        conn,
        job_id=95,
        company=None,
        title="ML Engineer 95",
        description_text="Alpha " * 80,
        url="https://example.com/95",
    )
    _insert_job(
        conn, job_id=705, company="   ", title="ML Engineer 705", last_seen=OLD, first_seen=OLD
    )
    _insert_job(conn, job_id=706, company="", title="ML Engineer 706")
    _insert_job(conn, job_id=800, company="", title="Extra Blank Company")
    _insert_job(conn, job_id=801, company="", title="Retired Blank", duplicate_of=95)

    # HIR-1327: remote-or-office (Remote (EU) + named city)
    _insert_job(
        conn,
        job_id=901,
        company="HybridOpen",
        title="AI Platform Engineer",
        city="Berlin",
        location_raw="Berlin / Remote",
        places=["Berlin", geo.REMOTE_EU],
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=902,
        company="HybridClosed",
        title="MLOps Engineer",
        city="Munich",
        location_raw="Munich or Remote",
        places=["Munich", geo.REMOTE_EU],
        first_seen=OLD,
        last_seen=OLD,
    )
    _insert_job(
        conn,
        job_id=903,
        company="RetiredHybrid",
        title="Dup Hybrid",
        city="Berlin",
        places=["Berlin", geo.REMOTE_EU],
        duplicate_of=901,
    )

    # HIR-1328: target ids 1073 and 1122
    _insert_job(
        conn,
        job_id=1073,
        company="USCorp",
        title="Remote AI Engineer - US",
        city=geo.REMOTE_EU,
        location_raw="Remote, United States",
        description_text="Must be located in the United States. " * 20,
        places=[geo.REMOTE_EU],
        url="https://jobs.example.com/1073",
    )
    _insert_job(
        conn,
        job_id=1122,
        company="UKCorp",
        title="AI Research Engineer",
        city=geo.REMOTE_EU,
        location_raw="Remote, UK",
        description_text="Candidates must have the right to work in the United Kingdom.",
        places=[geo.REMOTE_EU],
        url="https://jobs.example.com/1122",
    )

    # HIR-1330: full-length (>=400) non-legacy read jobs with 0 skill_mention rows
    long_text = "Detailed AI engineering role working on distributed systems. " * 10
    _insert_job(
        conn,
        job_id=1201,
        title="No Skills Open",
        family="ai-engineer",
        description_text=long_text,
        read_version="v10",
        last_seen=RECENT,
    )
    _insert_job(
        conn,
        job_id=1202,
        title="No Skills Closed",
        family="ml-engineer",
        description_text=long_text,
        read_version="v10",
        first_seen=OLD,
        last_seen=OLD,
    )
    # Should NOT count for HIR-1330: legacy, short, unread, or has skill_mention
    _insert_job(
        conn,
        job_id=1203,
        title="Legacy Job",
        description_text=long_text,
        read_version="legacy",
        extracted_version="legacy",
    )
    _insert_job(
        conn,
        job_id=1204,
        title="Short Job",
        description_text="Too short.",
        read_version="v10",
    )
    _insert_job(
        conn,
        job_id=1205,
        title="Unread Job",
        description_text=long_text,
        read_version=None,
        extracted_version=None,
    )
    _insert_job(
        conn,
        job_id=1206,
        title="Has Skills Job",
        description_text=long_text,
        read_version="v10",
    )
    conn.execute(
        """
        INSERT INTO skill_mention (
            job_id, skill_id, requirement, raw_text, taxonomy_version, extractor_version
        ) VALUES (1206, 'python', 'required', 'Python', 'v1', 'v10')
        """
    )

    # HIR-1214: 4 misread golden candidates (one > 10000 chars)
    _insert_job(
        conn, job_id=1063, company="GoldA", title="Golden 1063", description_text="Text 1063"
    )
    _insert_job(conn, job_id=393, company="GoldB", title="Golden 393", description_text="Text 393")
    _insert_job(
        conn,
        job_id=2856,
        company="GoldC",
        title="Golden 2856",
        description_text="X" * 10500,
    )
    _insert_job(
        conn, job_id=2814, company="GoldD", title="Golden 2814", description_text="Text 2814"
    )

    # HIR-475: forward-deployed-engineer proposed skills
    _insert_job(
        conn,
        job_id=3001,
        title="Forward Deployed Engineer",
        family="forward-deployed-engineer",
    )
    _insert_job(
        conn,
        job_id=3002,
        title="Senior Forward Deployed Engineer",
        family="forward-deployed-engineer",
    )
    _insert_job(
        conn,
        job_id=3003,
        title="Forward Deployed AI Engineer",
        family="forward-deployed-engineer",
    )
    conn.executemany(
        """
        INSERT INTO proposed_skill (job_id, label, raw_text, status, resolved_skill_id)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (3001, "  Terraform ", "Terraform", "pending", None),
            (3001, "terraform", "terraform", "pending", None),  # duplicate mention on same job
            (3002, "TERRAFORM", "TERRAFORM", "pending", None),
            (3001, "Customer Discovery", "customer discovery", "pending", None),
            (3002, "Ignored Accepted", "accepted", "accepted", "python"),
            (3003, "Ignored Rejected", "rejected", "rejected", None),
            (1201, "Not FDE", "not fde", "pending", None),
        ],
    )
    conn.commit()


def test_run_audit_conn_covers_all_six_sections() -> None:
    conn = db.connect(":memory:")
    try:
        _seed_db(conn)
        output = "\n".join(audit.run_audit_conn(conn, now=NOW))
    finally:
        conn.close()

    # HIR-1326
    assert "### HIR-1326: blank company & target jobs = 4" in output
    assert "id=95 " in output
    assert "id=705 " in output
    assert "id=706 " in output
    assert "id=800 " in output
    assert "id=801 " not in output
    assert "https://example.com/95" in output

    # HIR-1327
    assert "### HIR-1327: remote-or-office jobs = 2 (open=1, closed=1)" in output
    assert "id=901 status=open" in output
    assert "id=902 status=closed" in output
    assert "id=903 " not in output

    # HIR-1328
    assert "### HIR-1328: remote-is-eu target jobs = 2/2" in output
    assert "id=1073 " in output
    assert "id=1122 " in output
    assert "geo.places_of=" in output

    # HIR-1330
    assert "### HIR-1330: read-has-skills violations = 2 (open=1, closed=1)" in output
    assert "group status=open family=ai-engineer: 1" in output
    assert "group status=closed family=ml-engineer: 1" in output
    assert "sample id=1201 " in output
    assert "sample id=1202 " in output
    assert "id=1203 " not in output
    assert "id=1204 " not in output
    assert "id=1205 " not in output
    assert "id=1206 " not in output

    # HIR-1214
    expected_sha = hashlib.sha256(("X" * 10500).encode("utf-8")).hexdigest()
    assert "### HIR-1214: misread golden candidates = 4/4" in output
    assert "#### job=1063 " in output
    assert "#### job=393 " in output
    assert f"#### job=2856 status=open len=10500 truncated=true sha256={expected_sha} " in output
    assert "#### job=2814 " in output
    assert '  text="Text 1063"' in output

    # HIR-475
    assert (
        "### HIR-475: forward-deployed-engineer total_jobs=3 top_pending_proposed_skills=2"
        in output
    )
    assert "- terraform: jobs=2 mentions=3" in output
    assert "- customer discovery: jobs=1 mentions=1" in output
    assert "ignored accepted" not in output
    assert "ignored rejected" not in output
    assert "not fde" not in output


def test_hir1214_multiline_and_backticks_stay_within_repair_report_limit() -> None:
    conn = db.connect(":memory:")
    try:
        _seed_db(conn)
        expected_texts: dict[int, str] = {}
        for jid in audit.HIR1214_TARGET_IDS:
            multiline = "\n".join(
                [f"Job {jid} line {i}" for i in range(120)]
                + ["```python", f"print({jid})", "```", "Nice to have: PyTorch & CUDA"]
            )
            expected_texts[jid] = multiline
            conn.execute(
                "UPDATE job SET description_text = ? WHERE id = ?",
                (multiline, jid),
            )
        conn.commit()
        lines = audit.run_audit_conn(conn, now=NOW)
    finally:
        conn.close()

    output = "\n".join(lines)
    split_lines = output.splitlines()
    assert len(split_lines) < repair_report.MAX_LINES - 60
    assert not any(line.startswith("```") for line in split_lines)
    assert "```" not in output

    text_lines = [line for line in split_lines if line.startswith("  text=")]
    assert len(text_lines) == len(audit.HIR1214_TARGET_IDS)
    for jid, line in zip(audit.HIR1214_TARGET_IDS, text_lines, strict=True):
        parsed = json.loads(line.removeprefix("  text="))
        assert parsed == expected_texts[jid]

    rendered = repair_report.comment(
        "audit_remaining_hir1326.py",
        "dry",
        0,
        output,
        "https://github.com/chandlershortlidge/hiring-radar/actions/runs/1",
    )
    for header in (
        "### HIR-1326:",
        "### HIR-1327:",
        "### HIR-1328:",
        "### HIR-1330:",
        "### HIR-1214:",
        "### HIR-475:",
    ):
        assert header in rendered


def test_repair_guard_allows_audit_script() -> None:
    assert repair_guard.check("audit_remaining_hir1326.py") is None


def test_main_runs_against_file_db_and_apply_is_noop(tmp_path: Path, monkeypatch, capsys) -> None:
    db_path = tmp_path / "audit.db"
    conn = db.connect(db_path)
    try:
        _seed_db(conn)
    finally:
        conn.close()

    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    assert audit.main([]) == 0
    out = capsys.readouterr().out
    assert "### HIR-1326:" in out
    assert "### HIR-475:" in out

    assert audit.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out

    monkeypatch.setenv("HIRING_RADAR_DB", str(tmp_path / "missing.db"))
    assert audit.main([]) == 2
