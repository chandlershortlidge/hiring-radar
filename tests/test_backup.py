"""Tests for deploy/backup.sh (HIR-1169)."""

import gzip
import os
import sqlite3
import stat
import subprocess
from pathlib import Path

from app import accounts, db

ROOT = Path(__file__).resolve().parents[1]


def test_backup_strips_login_address_rows_and_keeps_other_tables_intact(tmp_path):
    """deploy/backup.sh deletes all login_address rows from the backup snapshot (and
    VACUUMs free pages) without touching the live database or other tables (HIR-1169)."""
    live_db = tmp_path / "hiring-radar.db"
    conn = db.connect(live_db)
    db.migrate(conn)
    now = "2026-12-21T12:00:00Z"
    accounts.user_for(conn, "email", "ada@example.com", "ada@example.com", now)
    assert accounts.take_address_slot(conn, "203.0.113.42", now, secret="backup-test-secret")
    stored_hash = conn.execute("SELECT address_hash FROM login_address").fetchone()[0]
    conn.commit()
    conn.close()

    # Stub `gcloud` so `gcloud storage cp <src> <dst>` copies the compressed backup locally.
    uploaded = tmp_path / "uploaded.db.gz"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_gcloud = fake_bin / "gcloud"
    fake_gcloud.write_text(f'#!/usr/bin/env bash\ncp "$3" "{uploaded}"\n')
    fake_gcloud.chmod(fake_gcloud.stat().st_mode | stat.S_IXUSR)

    # Run the real deploy/backup.sh with /var/lib/hiring-radar redirected to tmp_path.
    script_copy = tmp_path / "backup.sh"
    script_text = (
        (ROOT / "deploy" / "backup.sh").read_text().replace("/var/lib/hiring-radar", str(tmp_path))
    )
    script_copy.write_text(script_text)
    script_copy.chmod(0o755)

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}
    res = subprocess.run(["bash", str(script_copy)], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert uploaded.exists()

    # Decompress the uploaded backup and inspect both SQL tables and raw bytes.
    restored = tmp_path / "restored.db"
    raw_bytes = gzip.decompress(uploaded.read_bytes())
    restored.write_bytes(raw_bytes)
    assert stored_hash.encode() not in raw_bytes

    backup_conn = sqlite3.connect(restored)
    assert backup_conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert backup_conn.execute("SELECT count(*) FROM login_address").fetchone()[0] == 0
    assert backup_conn.execute("SELECT email FROM user").fetchall() == [("ada@example.com",)]
    backup_conn.close()

    # The live database still has its login_address row untouched.
    live_conn = sqlite3.connect(live_db)
    assert live_conn.execute("SELECT count(*) FROM login_address").fetchone()[0] == 1
    live_conn.close()
