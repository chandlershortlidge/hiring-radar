import ast
import sqlite3
from pathlib import Path

import pytest

from app import db


def test_migrate_creates_core_tables_and_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    applied = db.migrate(conn)
    assert applied[0] == 1 and applied == sorted(applied)
    assert db.migrate(conn) == []
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"job", "job_source", "screenshot", "skill_mention", "proposed_skill"} <= tables


def _job(conn):
    cur = conn.execute(
        "INSERT INTO job (description_text, first_seen, last_seen) VALUES ('jd', '2026-10-16T00:00:00Z', '2026-10-16T00:00:00Z')"
    )
    return cur.lastrowid


def test_same_source_id_cannot_be_inserted_twice(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    jid = _job(conn)
    row = (jid, "greenhouse", "123", "2026-10-16", "2026-10-16")
    sql = "INSERT INTO job_source (job_id, source, source_job_id, first_seen, last_seen) VALUES (?,?,?,?,?)"
    conn.execute(sql, row)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, row)


def test_manual_sources_may_share_null_source_id(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    jid = _job(conn)
    sql = "INSERT INTO job_source (job_id, source, first_seen, last_seen) VALUES (?, 'paste', 'x', 'x')"
    conn.execute(sql, (jid,))
    conn.execute(sql, (jid,))  # NULL source_job_id is distinct in SQLite UNIQUE


def test_unknown_source_and_requirement_are_rejected(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    jid = _job(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO job_source (job_id, source, first_seen, last_seen) VALUES (?, 'linkedin', 'x', 'x')",
            (jid,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version, extractor_version)"
            " VALUES (?, 'llms', 'mandatory', 'x', 1, 'v0')",
            (jid,),
        )


def test_deleting_a_job_cascades(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    jid = _job(conn)
    conn.execute(
        "INSERT INTO job_source (job_id, source, first_seen, last_seen) VALUES (?, 'paste', 'x', 'x')",
        (jid,),
    )
    conn.execute("DELETE FROM job WHERE id = ?", (jid,))
    assert conn.execute("SELECT COUNT(*) FROM job_source").fetchone()[0] == 0


def test_bad_migration_filename_is_rejected(tmp_path):
    (tmp_path / "1_oops.sql").write_text("SELECT 1;")
    with pytest.raises(ValueError):
        db.pending_migrations(set(), tmp_path)


def test_duplicate_version_is_rejected_even_when_already_applied(tmp_path):
    # HIR-499: the server had applied 031_a, so 031_b was skipped without a word.
    (tmp_path / "031_a.sql").write_text("SELECT 1;")
    (tmp_path / "031_b.sql").write_text("SELECT 1;")
    for applied in (set(), {31}):
        with pytest.raises(ValueError, match=r"031_a\.sql, 031_b\.sql"):
            db.pending_migrations(applied, tmp_path)


def test_every_real_migration_number_is_used_once():
    versions = [p.name[:3] for p in db.MIGRATIONS_DIR.glob("*.sql")]
    assert sorted(v for v in set(versions) if versions.count(v) > 1) == []
    db.pending_migrations(set())


def test_failed_migration_records_nothing(tmp_path):
    mdir = tmp_path / "m"
    mdir.mkdir()
    (mdir / "001_ok.sql").write_text("CREATE TABLE a (x INTEGER);")
    (mdir / "002_bad.sql").write_text("CREATE TABLE b (x INTEGER); THIS IS NOT SQL;")
    conn = db.connect(tmp_path / "t.db")
    with pytest.raises(sqlite3.Error):
        db.migrate(conn, mdir)
    applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    assert applied == {1}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "b" not in tables


def test_every_feed_adapter_source_is_allowed_by_the_schema(tmp_path):
    # Regression: arbeitsagentur/jsearch postings hit the job_source CHECK at ingest.
    from app.sources import (
        arbeitnow,
        arbeitsagentur,
        ashby,
        greenhouse,
        join,
        jsearch,
        lever,
        startup_jobs,
    )

    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    job_id = _job(conn)
    for i, mod in enumerate(
        (arbeitnow, arbeitsagentur, ashby, greenhouse, join, jsearch, lever, startup_jobs)
    ):
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, first_seen, last_seen) "
            "VALUES (?, ?, ?, 'now', 'now')",
            (job_id, mod.SOURCE, f"id{i}"),
        )


def test_migration_007_keeps_existing_job_source_rows(tmp_path):
    import shutil

    old = tmp_path / "old"
    old.mkdir()
    for p in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if int(p.name[:3]) < 7:
            shutil.copy(p, old / p.name)
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn, old)
    job_id = _job(conn)
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen, posted_at) "
        "VALUES (?, 'arbeitnow', 'a1', 'u', 'f', 'l', 'p')",
        (job_id,),
    )
    conn.commit()
    db.migrate(conn)
    rows = [
        tuple(r)
        for r in conn.execute(
            "SELECT job_id, source, source_job_id, url, first_seen, last_seen, posted_at FROM job_source"
        )
    ]
    assert rows == [(job_id, "arbeitnow", "a1", "u", "f", "l", "p")]
    conn.execute("DELETE FROM job WHERE id=?", (job_id,))  # cascade still wired
    assert conn.execute("SELECT COUNT(*) FROM job_source").fetchone()[0] == 0


def test_migration_017_backfills_a_family_on_every_existing_job(tmp_path):
    """A database with rows from before 017 comes out of the migration with no null family,
    and the column refuses a family outside the five (HIR-186)."""
    import shutil

    old = tmp_path / "old"
    old.mkdir()
    for p in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if int(p.name[:3]) < 17:
            shutil.copy(p, old / p.name)
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn, old)
    for title in ("Senior Data Scientist", "MLOps Engineer", "AI Engineer", None):
        conn.execute(
            "INSERT INTO job (title, description_text, first_seen, last_seen)"
            " VALUES (?, 'jd', '2026-10-16T00:00:00Z', '2026-10-16T00:00:00Z')",
            (title,),
        )
    conn.commit()
    assert 17 in db.migrate(conn)
    assert conn.execute("SELECT COUNT(*) FROM job WHERE family IS NULL").fetchone()[0] == 0
    assert [r[0] for r in conn.execute("SELECT family FROM job ORDER BY id")] == [
        "data-scientist",
        "ml-platform",
        "ai-engineer",
        "ai-engineer",
    ]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE job SET family='nonsense' WHERE id=1")


# --- 018: the two append-only tables refuse to lose a row (HIR-209) -------------------


def _log_row(conn, job_id=None):
    conn.execute(
        "INSERT INTO extraction_log (job_id, extractor_version, taxonomy_version, model,"
        " raw_output, usage, input_sha256) VALUES (?, 'v1', 2, 'model-x', '{}', '{}', 'abc')",
        (job_id,),
    )
    return conn.execute("SELECT id FROM extraction_log ORDER BY id DESC").fetchone()[0]


def _label_row(conn):
    conn.execute("INSERT INTO label_answer (run, golden_id, labeler) VALUES ('r1', 'g1', 'A')")
    return conn.execute("SELECT id FROM label_answer ORDER BY id DESC").fetchone()[0]


def test_a_stored_reading_cannot_be_changed_or_deleted(tmp_path):
    """016 says extraction_log is append-only; 018 makes the database say so too."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    job_id = _job(conn)
    rid = _log_row(conn, job_id)
    for sql, args in [
        ("UPDATE extraction_log SET raw_output='{\"x\":1}' WHERE id=?", (rid,)),
        ("UPDATE extraction_log SET model='other' WHERE id=?", (rid,)),
        ("UPDATE extraction_log SET job_id=NULL, model='other' WHERE id=?", (rid,)),
        ("UPDATE extraction_log SET created_at='2020-01-01T00:00:00Z' WHERE id=?", (rid,)),
        ("DELETE FROM extraction_log WHERE id=?", (rid,)),
    ]:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql, args)
    assert conn.execute("SELECT COUNT(*) FROM extraction_log").fetchone()[0] == 1


def test_a_reading_may_still_be_moved_or_unlinked_but_not_rewritten(tmp_path):
    """The guard freezes the reading, not which posting it hangs off: dropping a posting
    unlinks its readings (016) and folding a duplicate moves them (HIR-208)."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    job_id = _job(conn)
    rid = _log_row(conn, job_id)
    conn.execute("DELETE FROM job WHERE id=?", (job_id,))
    assert [tuple(r) for r in conn.execute("SELECT id, job_id, model FROM extraction_log")] == [
        (rid, None, "model-x")
    ]
    # Both link changes are allowed when written by hand too, so the guard does not depend
    # on recursive_triggers being off.
    keep, drop = _job(conn), _job(conn)
    rid2 = _log_row(conn, drop)
    conn.execute("UPDATE extraction_log SET job_id=? WHERE job_id=?", (keep, drop))
    conn.execute("UPDATE extraction_log SET job_id=NULL WHERE id=?", (rid2,))
    # ...but not when anything about the reading itself changes with it.
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute(
            "UPDATE extraction_log SET job_id=?, input_sha256='other' WHERE id=?", (keep, rid2)
        )


def test_a_stored_label_cannot_be_changed_or_deleted(tmp_path):
    """label_answer has no job link, so every UPDATE and DELETE is refused (HIR-209)."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    lid = _label_row(conn)
    for sql in (
        "UPDATE label_answer SET answer='{}' WHERE id=?",
        "DELETE FROM label_answer WHERE id=?",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql, (lid,))
    assert conn.execute("SELECT COUNT(*) FROM label_answer").fetchone()[0] == 1


def test_appending_to_the_two_tables_is_untouched(tmp_path):
    """The guard refuses changes, not new rows: the import that loads a labelling run and
    the pipeline that logs a reading both still work."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    job_id = _job(conn)
    _log_row(conn, job_id)
    _log_row(conn, job_id)
    _label_row(conn)
    conn.execute(
        "INSERT OR IGNORE INTO label_answer (run, golden_id, labeler) VALUES ('r1', 'g1', 'A')"
    )
    assert conn.execute("SELECT COUNT(*) FROM extraction_log").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM label_answer").fetchone()[0] == 1


def _direct_opens(source: str) -> list[int]:
    """Line numbers where a file opens a database with `sqlite3.connect` itself, under any
    name it was imported as. Read from the syntax tree, so a mention in a comment or a
    docstring is not a hit."""
    tree = ast.parse(source)
    modules, functions = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.asname or a.name for a in node.names if a.name == "sqlite3"}
        elif isinstance(node, ast.ImportFrom) and node.module == "sqlite3":
            functions |= {a.asname or a.name for a in node.names if a.name == "connect"}
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if (
            isinstance(f, ast.Attribute)
            and f.attr == "connect"
            and isinstance(f.value, ast.Name)
            and f.value.id in modules
        ):
            hits.append(node.lineno)
        elif isinstance(f, ast.Name) and f.id in functions:
            hits.append(node.lineno)
    return hits


def test_the_check_for_direct_opens_sees_every_spelling():
    assert _direct_opens("import sqlite3\nc = sqlite3.connect('x')\n") == [2]
    assert _direct_opens("import sqlite3 as sq\n\nc = sq.connect('x')\n") == [3]
    assert _direct_opens("from sqlite3 import connect\nc = connect('x')\n") == [2]
    assert _direct_opens("from sqlite3 import connect as go\nc = go('x')\n") == [2]
    assert _direct_opens("def f():\n    import sqlite3\n    return sqlite3.connect('x')\n") == [3]
    # the shared way, and a mention that is not a call
    assert _direct_opens("from app.db import connect\nc = connect('x')\n") == []
    assert (
        _direct_opens("import sqlite3\n# sqlite3.connect('x')\ndef f(c: sqlite3.Connection): ...\n")
        == []
    )


def test_no_script_opens_the_database_file_itself():
    """HIR-212: `db.connect` switches on the database's checking of links between rows;
    `sqlite3.connect` leaves it off, so a script that opens the file itself could delete a
    posting and leave its readings pointing at nothing, with no error."""
    scripts = sorted((Path(__file__).resolve().parent.parent / "scripts").rglob("*.py"))
    assert scripts
    found = {f"{p.name}:{line}" for p in scripts for line in _direct_opens(p.read_text())}
    assert not found, f"open the database with app.db.connect, not sqlite3.connect: {sorted(found)}"


def test_a_write_waits_for_another_process_lock_instead_of_failing(tmp_path):
    """8 Dec: a deploy held the database for over 5 s and the US poll died with
    "database is locked" before reading its postings. A write now waits for the lock."""
    import threading
    import time

    from app import db

    path = tmp_path / "w.db"
    holder = db.connect(path, same_thread=False)
    holder.execute("CREATE TABLE t (x INTEGER)")
    holder.commit()
    holder.execute("BEGIN IMMEDIATE")
    holder.execute("INSERT INTO t VALUES (1)")

    threading.Timer(1.0, holder.commit).start()  # the other process finishes after 1 s
    writer = db.connect(path, same_thread=False)
    start = time.monotonic()
    writer.execute("INSERT INTO t VALUES (2)")
    writer.commit()
    assert time.monotonic() - start >= 0.5
    assert db.LOCK_WAIT_S >= 60
    assert writer.execute("SELECT count(*) FROM t").fetchone()[0] == 2


@pytest.mark.parametrize(
    "migration",
    [
        "ALTER TABLE t ADD COLUMN outcome TEXT;",  # 10 Dec: "duplicate column name: outcome"
        "INSERT INTO t (x) VALUES (1);",  # runs cleanly twice: only the bookkeeping row clashes
    ],
)
def test_two_connections_applying_the_same_migration_at_once_both_succeed(
    tmp_path, monkeypatch, migration
):
    """HIR-757: two requests both read a migration as pending, both tried it, and the loser
    failed. Now the loser's attempt is undone whole and it carries on."""
    import threading

    mdir = tmp_path / "m"
    mdir.mkdir()
    (mdir / "001_t.sql").write_text("CREATE TABLE t (x INTEGER);")
    path = tmp_path / "race.db"
    setup = db.connect(path)
    db.migrate(setup, mdir)
    setup.close()
    (mdir / "002_change.sql").write_text(migration)  # the deploy puts a new change on disk
    # Both connections have read "002 is pending" before either applies it.
    both_read = threading.Barrier(2, timeout=10)
    real_pending = db.pending_migrations

    def pending_then_wait(applied, migrations_dir=db.MIGRATIONS_DIR):
        out = real_pending(applied, migrations_dir)
        both_read.wait()
        return out

    monkeypatch.setattr(db, "pending_migrations", pending_then_wait)
    results, errors = [], []

    def run():
        c = db.connect(path, same_thread=False)
        try:
            results.append(db.migrate(c, mdir))
        except Exception as e:  # noqa: BLE001 — the test asserts there were none
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert errors == []
    assert sorted(results) == [[], [2]]
    check = db.connect(path)
    assert [r[0] for r in check.execute("SELECT version FROM schema_migrations ORDER BY 1")] == [
        1,
        2,
    ]
    if migration.startswith("INSERT"):
        assert check.execute("SELECT count(*) FROM t").fetchone()[0] == 1


# A jobs-like table with a full-text index kept in step by triggers, as the real `job`
# table has: an UPDATE on it is the shape that failed at once in HIR-900.
_JOB_WITH_FULL_TEXT = """
CREATE TABLE t (x TEXT);
INSERT INTO t VALUES ('a');
CREATE VIRTUAL TABLE t_fts USING fts5(x, content='t');
INSERT INTO t_fts (t_fts) VALUES ('rebuild');
CREATE TRIGGER t_fts_update AFTER UPDATE ON t BEGIN
  INSERT INTO t_fts (t_fts, rowid, x) VALUES ('delete', old.rowid, old.x);
  INSERT INTO t_fts (rowid, x) VALUES (new.rowid, new.x);
END;
"""
_UPDATE_EVERY_ROW = "UPDATE t SET x = x || 'b';"


def _db_with_pending_update(tmp_path):
    mdir = tmp_path / "m"
    mdir.mkdir()
    (mdir / "001_t.sql").write_text(_JOB_WITH_FULL_TEXT)
    path = tmp_path / "fts.db"
    setup = db.connect(path)
    db.migrate(setup, mdir)
    setup.close()
    (mdir / "002_update.sql").write_text(_UPDATE_EVERY_ROW)
    return path, mdir


def test_a_migration_that_updates_an_indexed_table_waits_for_another_writer(tmp_path):
    """HIR-900: with another program saving, a migration that began by updating the jobs
    table failed at once with "database is locked" instead of waiting its turn."""
    import threading

    path, mdir = _db_with_pending_update(tmp_path)
    holder = db.connect(path, same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    holder.execute("CREATE TABLE other (y INTEGER)")
    threading.Timer(1.0, holder.commit).start()  # the other program finishes after 1 s

    conn = db.connect(path)
    assert db.migrate(conn, mdir) == [2]
    assert conn.execute("SELECT x FROM t").fetchone()[0] == "ab"
    assert conn.execute("SELECT count(*) FROM t_fts WHERE t_fts MATCH 'ab'").fetchone()[0] == 1


def test_a_migration_that_updates_an_indexed_table_survives_a_rival_applying_it(
    tmp_path, monkeypatch
):
    """HIR-900: two connections both read the update as pending; one applies it while the
    other waits, and the other then carries on without an error or a second update."""
    import threading

    path, mdir = _db_with_pending_update(tmp_path)
    both_read = threading.Barrier(2, timeout=10)
    real_pending = db.pending_migrations

    def pending_then_wait(applied, migrations_dir=db.MIGRATIONS_DIR):
        out = real_pending(applied, migrations_dir)
        both_read.wait()
        return out

    monkeypatch.setattr(db, "pending_migrations", pending_then_wait)
    results, errors = [], []

    def run():
        c = db.connect(path, same_thread=False)
        try:
            results.append(db.migrate(c, mdir))
        except Exception as e:  # noqa: BLE001 — the test asserts there were none
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert errors == []
    assert sorted(results) == [[], [2]]
    check = db.connect(path)
    assert check.execute("SELECT x FROM t").fetchone()[0] == "ab"  # updated once, not twice


def test_readonly_reuses_thread_local_connection_and_reopens_on_file_replacement(tmp_path):
    p = tmp_path / "ro.db"
    c = db.connect(p)
    c.execute("CREATE TABLE t (v INT)")
    c.execute("INSERT INTO t VALUES (1)")
    c.commit()
    c.close()

    with db.readonly(p) as c1:
        assert c1.execute("SELECT v FROM t").fetchall()[0][0] == 1
        id1 = id(c1)
    with db.readonly(p) as c2:
        assert id(c2) == id1

    # Replace the file atomically (new inode): readonly must open the new file.
    p2 = tmp_path / "ro-new.db"
    c = db.connect(p2)
    c.execute("CREATE TABLE t (v INT)")
    c.execute("INSERT INTO t VALUES (2)")
    c.commit()
    c.close()
    p2.replace(p)

    with db.readonly(p) as c3:
        assert id(c3) != id1
        assert c3.execute("SELECT v FROM t").fetchall()[0][0] == 2


def test_migration_060_adds_job_source_folded_with_check(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    jid = _job(conn)
    conn.execute(
        "INSERT INTO job_source (job_id, source, first_seen, last_seen)"
        " VALUES (?, 'jsearch', '2026-11-01T00:00:00Z', '2026-11-01T00:00:00Z')",
        (jid,),
    )
    assert conn.execute("SELECT folded FROM job_source WHERE job_id = ?", (jid,)).fetchone()[0] == 0
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO job_source (job_id, source, first_seen, last_seen, folded)"
            " VALUES (?, 'jsearch', '2026-11-01T00:00:00Z', '2026-11-01T00:00:00Z', 2)",
            (jid,),
        )
