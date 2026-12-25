"""Regression tests for the test-only SQLite speedup in tests/conftest.py (HIR-1290)."""

import sqlite3

import pytest

import tests.conftest as test_conftest
from app import db


def _schema_signature(conn: sqlite3.Connection) -> tuple[list[tuple[str, str, str]], list[int]]:
    objects = [
        (r[0], r[1], r[2] or "")
        for r in conn.execute(
            "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall()
    ]
    versions = [
        r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")
    ]
    return objects, versions


def test_fast_migrate_matches_real_migrate_schema_and_versions(tmp_path):
    fast = db.connect(tmp_path / "fast.db")
    real = test_conftest._ORIG_CONNECT(":memory:", setup_wal=False)
    try:
        fast_versions = db.migrate(fast)
        real_versions = test_conftest._ORIG_MIGRATE(real, test_conftest._ORIG_MIGRATIONS_DIR)
        assert fast_versions == real_versions
        assert fast_versions[0] == 1 and fast_versions == sorted(fast_versions)
        assert _schema_signature(fast) == _schema_signature(real)
        assert db.migrate(fast) == []
    finally:
        fast.close()
        real.close()


def test_fast_connect_keeps_wal_and_foreign_keys_while_disabling_fsync(tmp_path):
    path = tmp_path / "wal.db"
    conn = db.connect(path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 0
        db.migrate(conn)
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_production_connect_keeps_default_synchronous_durability(tmp_path):
    conn = test_conftest._ORIG_CONNECT(tmp_path / "prod.db")
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA synchronous").fetchone()[0] != 0
    finally:
        conn.close()


def test_fast_migrate_falls_back_for_custom_dir_nonempty_db_and_monkeypatched_pending(
    tmp_path, monkeypatch
):
    # Custom migrations directory
    mdir = tmp_path / "custom"
    mdir.mkdir()
    (mdir / "001_only.sql").write_text("CREATE TABLE only_custom (x INTEGER);")
    c1 = db.connect(tmp_path / "c1.db")
    try:
        assert db.migrate(c1, mdir) == [1]
        tables = {r[0] for r in c1.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert tables == {"schema_migrations", "only_custom"}
    finally:
        c1.close()

    # Non-empty DB (e.g., partial migration) must not be overwritten by the template
    c2 = db.connect(tmp_path / "c2.db")
    try:
        c2.execute("CREATE TABLE sentinel (v TEXT)")
        c2.execute("INSERT INTO sentinel VALUES ('keep-me')")
        c2.commit()
        applied = db.migrate(c2)
        assert applied
        assert c2.execute("SELECT v FROM sentinel").fetchone()[0] == "keep-me"
    finally:
        c2.close()

    # Monkeypatched pending_migrations bypasses template
    called = []
    real_pending = test_conftest._ORIG_PENDING_MIGRATIONS

    def spy_pending(applied, migrations_dir=db.MIGRATIONS_DIR):
        called.append(migrations_dir)
        return real_pending(applied, migrations_dir)

    monkeypatch.setattr(db, "pending_migrations", spy_pending)
    c3 = db.connect(tmp_path / "c3.db")
    try:
        db.migrate(c3)
        assert called == [test_conftest._ORIG_MIGRATIONS_DIR]
    finally:
        c3.close()


def test_fast_migrate_still_refuses_readonly_connection(tmp_path):
    path = tmp_path / "empty.db"
    db.connect(path).close()
    ro = db.connect_readonly(path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            db.migrate(ro)
    finally:
        ro.close()
