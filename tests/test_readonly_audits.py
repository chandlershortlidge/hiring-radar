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
                             first_seen, last_seen, repost_count, created_at, family)
            VALUES (1, 'OpenAI', 'AI Engineer', 'ai engineer', 'San Francisco', 'San Francisco',
                    ?, ?, ?, 0, ?, 'ai-engineer')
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
    assert mod.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out


def test_audit_live_checks_hir1023_counts_and_detects_truncation(tmp_path, monkeypatch, capsys):
    db_path = _seed_db(tmp_path)
    mod = _load("audit_live_checks_hir1023")
    lines = mod.run_audit(
        str(db_path),
        fetch_details=lambda refnr: {
            "stellenangebotsTitel": "ML Engineer",
            "stellenangebotsBeschreibung": "Short text before Latenz <ca. 50 ms and lots more requirements after the stray bracket!",
        },
    )
    text = "\n".join(lines)
    assert "HIR-418: board_to_add WHERE ticket IS NULL = 1" in text
    assert "HIR-131: proposed_skill datadog distinct jobs = 1" in text
    assert "HIR-327: open job_flag rows = 0" in text
    assert "likely_truncated=1" in text
    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    assert mod.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out


def test_audit_postings_hir156_hir35_hir682(tmp_path, monkeypatch, capsys):
    db_path = _seed_db(tmp_path)
    mod = _load("audit_postings_hir156_hir35_hir682")
    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    assert mod.main([]) == 0
    out = capsys.readouterr().out
    assert "#### OpenAI (1 sampled)" in out
    assert "HIR-35: 30-posting work-practice sample (from 2 open jobs)" in out
    assert (
        "HIR-682: Company-page remote EU/Europe/Germany postings since 2026-12-01 (1 hits)" in out
    )
    assert "job=3 EuroAI" in out
    assert mod.main(["--apply"]) == 0
    assert "read-only audit; nothing modified" in capsys.readouterr().out
