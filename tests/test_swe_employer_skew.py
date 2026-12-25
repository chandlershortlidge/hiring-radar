"""Employer-concentration launch-readiness gate for incubating career tracks (HIR-1300)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import admin, db, ingest, scope
from app.sources import Posting

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402
import swe_readiness_audit  # noqa: E402

WHEN = "2026-12-20T07:00:00Z"
TEXT = "Build backend distributed systems in Go and PostgreSQL with automated tests." * 4


def _make_rows(place: str, counts: list[tuple[str, int]]) -> list[tuple[str, str]]:
    return [(place, comp) for comp, n in counts for _ in range(n)]


def test_employer_concentration_threshold_boundary():
    """Exactly 20.0% top-3 share passes; 21% fails; empty city fails."""
    # 20 distinct employers with 5 postings each -> 100 postings, top-3 = 15 (15%) -> PASS
    # 15 distinct employers: top-3 have 7+7+6=20 out of 100 (20.0%) -> PASS
    at_boundary = _make_rows(
        "Berlin",
        [("A", 7), ("B", 7), ("C", 6)] + [(f"Co{i}", 5) for i in range(16)],
    )
    # 21 out of 100 (21.0%) -> HOLD
    over_boundary = _make_rows(
        "New York",
        [("Anthropic", 8), ("OpenAI", 7), ("Ramp", 6)]
        + [(f"Co{i}", 5) for i in range(15)]
        + [("Extra", 4)],
    )
    res = {
        r.place: r
        for r in admin.employer_concentration(
            [*at_boundary, *over_boundary], ("Berlin", "New York", "London")
        )
    }
    assert res["Berlin"].postings == 100
    assert res["Berlin"].top3_share == pytest.approx(0.20)
    assert res["Berlin"].passes is True

    assert res["New York"].postings == 100
    assert res["New York"].top3_share == pytest.approx(0.21)
    assert res["New York"].passes is False
    assert [name for name, _ in res["New York"].top3] == ["Anthropic", "OpenAI", "Ramp"]

    assert res["London"].postings == 0
    assert res["London"].employers == 0
    assert res["London"].passes is False


def test_employer_concentration_groups_case_and_whitespace_insensitively():
    """Anthropic / anthropic / ' ANTHROPIC ' must count as a single employer."""
    rows = [
        ("New York", "Anthropic"),
        ("New York", " anthropic "),
        ("New York", "ANTHROPIC"),
        *[("New York", f"Other{i}") for i in range(17)],
    ]
    [ny] = admin.employer_concentration(rows, ("New York",))
    assert ny.postings == 20
    assert ny.employers == 18
    # Top-3 = Anthropic (3) + Other0 (1) + Other1 (1) = 5/20 = 25% > 20% -> HOLD
    assert ny.top3[0][1] == 3
    assert ny.top3_share == pytest.approx(0.25)
    assert ny.passes is False


def test_track_employer_skew_excludes_duplicates_and_counts_multi_city(tmp_path):
    p = tmp_path / "t.db"
    conn = db.connect(p)
    db.migrate(conn)
    # Insert 20 distinct Berlin SWE jobs (top-3 = 3/20 = 15% -> PASS)
    for i in range(20):
        posting = Posting(
            "greenhouse",
            f"b-{i}",
            f"https://example.com/b-{i}",
            f"BerlinCo{i}",
            "Senior Software Engineer",
            "Berlin",
            TEXT,
        )
        ingest.ingest_one(conn, posting, WHEN)
    # Add a retired duplicate copy for BerlinCo0 — must NOT inflate BerlinCo0's count
    conn.execute(
        "INSERT INTO job (company, title, title_key, city, description_text, family,"
        " first_seen, last_seen, duplicate_of)"
        " VALUES ('BerlinCo0', 'Senior Software Engineer', 'k', 'Berlin', ?, 'software-engineer',"
        " ?, ?, 1)",
        (TEXT, WHEN, WHEN),
    )
    dup_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, 'Berlin')", (dup_id,))

    # Insert 4 NYC SWE jobs from 2 employers -> top-3 = 100% -> HOLD
    for i, comp in enumerate(("Anthropic", "Anthropic", "OpenAI", "Anthropic")):
        posting = Posting(
            "greenhouse",
            f"ny-{i}",
            f"https://example.com/ny-{i}",
            comp,
            f"Software Engineer {i}",
            "New York, NY",
            TEXT,
        )
        ingest.ingest_one(conn, posting, WHEN)
    conn.commit()

    skew = {
        r.place: r
        for r in admin.track_employer_skew(conn, "software-engineer", places=("Berlin", "New York"))
    }
    assert skew["Berlin"].postings == 20
    assert skew["Berlin"].passes is True
    assert skew["New York"].postings == 4
    assert skew["New York"].passes is False
    assert skew["New York"].top3 == (("Anthropic", 3), ("OpenAI", 1))
    conn.close()


def test_admin_page_renders_employer_skew_section_without_colliding_city_rows():
    rows = [
        admin.Row(
            admin.PLACE,
            "Berlin",
            scope.LIVE,
            scope.READ_NOW,
            10,
            8,
            0,
            "2026-12-01",
            "2026-12-20",
            20,
            2,
            None,
        ),
        admin.Row(
            admin.TRACK,
            "software-engineer",
            scope.INCUBATING,
            scope.READ_LATER,
            24,
            20,
            24,
            "2026-12-01",
            "2026-12-20",
            20,
            2,
            admin.Ready(False, 0, None),
        ),
    ]
    skew = {
        "software-engineer": [
            admin.EmployerSkew("Berlin", 20, 20, (("Co0", 1), ("Co1", 1), ("Co2", 1)), 0.15, True),
            admin.EmployerSkew("New York", 4, 2, (("Anthropic", 3), ("OpenAI", 1)), 1.0, False),
        ]
    }
    html_out = admin.page(rows, [], WHEN, track_skew=skew)
    assert "Employer concentration (incubating tracks)" in html_out
    assert "software-engineer · Berlin" in html_out
    assert "software-engineer · New York" in html_out
    assert "PASS" in html_out and "HOLD" in html_out


def test_swe_readiness_audit_cli_and_repair_guard(tmp_path):
    assert repair_guard.check("swe_readiness_audit.py") is None
    p = tmp_path / "copy.db"
    conn = db.connect(p)
    db.migrate(conn)
    ingest.ingest_one(
        conn,
        Posting(
            "greenhouse",
            "1",
            "https://example.com/1",
            "Anthropic",
            "Software Engineer",
            "New York, NY",
            TEXT,
        ),
        WHEN,
    )
    conn.commit()
    conn.close()

    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "swe_readiness_audit.py")],
        env={**os.environ, "HIRING_RADAR_DB": str(p)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "top-3 share <= 20%" in res.stdout
    assert "New York" in res.stdout and "HOLD" in res.stdout
    assert "Anthropic (1)" in res.stdout
    assert swe_readiness_audit.main(["--apply"]) == 0
