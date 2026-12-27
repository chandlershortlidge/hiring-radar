"""Offline tests for the read-only live DB audit scripts (HIR-496, HIR-1023, HIR-156, HIR-35, HIR-682)."""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed_db(tmp_path: Path) -> Path:
    from app import db

    p = tmp_path / "copy.db"
    conn = db.connect(p)
    db.migrate(conn)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conn:
        conn.execute(
            """
            INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,
                             first_seen, last_seen, repost_count, created_at, family,
                             extracted_version, read_version)
            VALUES (1, 'OpenAI', 'AI Engineer', 'ai engineer', 'San Francisco', 'San Francisco',
                    ?, ?, ?, 0, ?, 'ai-engineer', 'test-v1', 'test-v1')
            """,
            ("Requirements: Python, PyTorch, strong collaboration. " * 20, now, now, now),
        )
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (1, 'San Francisco')")
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen) "
            "VALUES (1, 'greenhouse', 'gh-1', 'https://boards.greenhouse.io/openai/jobs/1', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,
                             first_seen, last_seen, repost_count, created_at, family)
            VALUES (2, 'Acme GmbH', 'ML Engineer', 'ml engineer', 'Berlin', 'Remote EU',
                    ?, '2026-12-03T10:00:00Z', ?, 0, '2026-12-03T10:00:00Z', 'ml-engineer')
            """,
            ("Short text before", now),
        )
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (2, 'Remote (EU)')")
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen) "
            "VALUES (2, 'arbeitsagentur', 'aa-2', 'https://www.arbeitsagentur.de/jobsuche/jobdetail/aa-2', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,
                             first_seen, last_seen, repost_count, created_at, family)
            VALUES (3, 'EuroAI', 'Applied AI Engineer', 'applied ai engineer', 'Berlin', 'Remote Europe',
                    ?, '2026-12-04T10:00:00Z', ?, 0, '2026-12-04T10:00:00Z', 'ai-engineer')
            """,
            (
                "This role is remote across Europe / EU with flexible hours and strong Python skills. "
                "Requirements include ML systems and distributed training. "
                + ("We offer great benefits and hybrid office in Berlin. " * 10),
                now,
            ),
        )
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (3, 'Berlin')")
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen) "
            "VALUES (3, 'ashby', 'ash-3', 'https://jobs.ashbyhq.com/euroai/3', ?, ?)",
            (now, now),
        )
        # Unread OpenAI SF posting (longer than job 1) must not crowd out read postings in HIR-156.
        conn.execute(
            """
            INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,
                             first_seen, last_seen, repost_count, created_at, family)
            VALUES (4, 'OpenAI', 'Unread Engineer', 'unread engineer', 'San Francisco', 'San Francisco',
                    ?, ?, ?, 0, ?, 'ai-engineer')
            """,
            ("Requirements: Unread long posting. " * 40, now, now, now),
        )
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (4, 'San Francisco')")
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen) "
            "VALUES (4, 'greenhouse', 'gh-4', 'https://boards.greenhouse.io/openai/jobs/4', ?, ?)",
            (now, now),
        )
        # Manual LinkedIn posting must be excluded from HIR-682 company-page hits.
        conn.execute(
            """
            INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,
                             first_seen, last_seen, repost_count, created_at, family)
            VALUES (5, 'ManualCo', 'AI Engineer', 'ai engineer', 'Berlin', 'Remote EU',
                    ?, '2026-12-05T10:00:00Z', ?, 0, '2026-12-05T10:00:00Z', 'ai-engineer')
            """,
            ("Remote EU position working with Python and LLMs. " * 15, now),
        )
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (5, 'Berlin')")
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, found_via, first_seen, last_seen) "
            "VALUES (5, 'url', NULL, 'https://www.linkedin.com/jobs/view/5', 'linkedin', ?, ?)",
            (now, now),
        )
        # Retired job violating constraints 12 (timestamp-shape) and 24 (whole-answers).
        conn.execute(
            """
            INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,
                             first_seen, last_seen, repost_count, created_at, family,
                             duplicate_of, seniority, seniority_basis)
            VALUES (6, 'OldCo', 'Old AI', 'old ai', 'Berlin', 'Berlin', 'Short',
                    ?, ?, 0, 'bad-ts', 'ai-engineer', 1, 'senior', NULL)
            """,
            (now, now),
        )
        conn.execute(
            "INSERT INTO proposed_skill (job_id, label, raw_text, status) "
            "VALUES (1, 'datadog', 'Monitoring with Datadog', 'pending')"
        )
        conn.execute(
            "INSERT INTO board_to_add (source, token, company, url, recorded_at) "
            "VALUES ('ashby', 'foo', 'Foo', 'https://jobs.ashbyhq.com/foo', ?)",
            (now,),
        )
    conn.close()
    return p


def test_audit_invariants_hir496_runs_and_apply_is_noop(tmp_path, monkeypatch, capsys):
    db_path = _seed_db(tmp_path)
    mod = _load("audit_invariants_hir496")
    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    assert mod.main([]) == 0
    out = capsys.readouterr().out
    assert "### Invariants audit" in out
    assert "Proposed constraint violation counts" in out
    assert "- 9 known-place (job_place outside PLACE_STATE): 0" in out
    assert "- 12 timestamp-shape job: 1" in out
    assert "- 24 whole-answers (job half answer): 1" in out
    assert mod.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out


def test_audit_live_checks_hir1023_counts_and_detects_truncation(tmp_path, monkeypatch, capsys):
    db_path = _seed_db(tmp_path)
    mod = _load("audit_live_checks_hir1023")
    # Omit stellenangebotsTitel from details to verify the fallback to r["title"].
    lines = mod.run_audit(
        str(db_path),
        fetch_details=lambda refnr: {
            "stellenangebotsBeschreibung": "Short text before Latenz <ca. 50 ms and lots more requirements after the stray bracket!",
        },
    )
    text = "\n".join(lines)
    assert "HIR-418: board_to_add WHERE ticket IS NULL = 1" in text
    assert "HIR-131: proposed_skill datadog distinct jobs = 1" in text
    assert "HIR-327: open job_flag rows = 0" in text
    assert "checked=1/1 skipped=0 errors=0 likely_truncated=1" in text

    # Empty details yields posting=None and increments skipped.
    skipped_lines = mod.run_audit(str(db_path), fetch_details=lambda refnr: {})
    assert "checked=1/1 skipped=1 errors=0 likely_truncated=0" in "\n".join(skipped_lines)

    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    monkeypatch.setattr(
        mod.sources,
        "fetch_json",
        lambda url, headers=None, timeout=30: {"stellenangebotsBeschreibung": "Short text before"},
    )
    assert mod.main([]) == 0
    assert "checked=1/1 skipped=0 errors=0 likely_truncated=0" in capsys.readouterr().out
    assert mod.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out


def test_audit_postings_hir156_hir35_hir682(tmp_path, monkeypatch, capsys):
    db_path = _seed_db(tmp_path)
    mod = _load("audit_postings_hir156_hir35_hir682")
    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    assert mod.main([]) == 0
    out = capsys.readouterr().out
    hir156, rest = out.split("### HIR-35:", 1)
    hir35, hir682 = rest.split("### HIR-682:", 1)
    assert "#### OpenAI (1 sampled)" in hir156
    assert "Unread Engineer" not in hir156
    assert "[job=1] OpenAI" in hir156
    assert "30-posting work-practice sample (from 4 open jobs)" in hir35
    assert "Company-page remote EU/Europe/Germany postings since 2026-12-01 (1 hits)" in hir682
    assert "job=3 EuroAI" in hir682
    assert "ManualCo" not in hir682
    assert mod.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out
