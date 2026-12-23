"""SQLite connection and schema migrations.

Does: open the database with foreign keys on, and apply any numbered SQL files in
app/migrations/ that have not been applied yet, in order, each in its own transaction.

Also: open a database for reading only (`connect_readonly`), for a command that must be
safe to point at the live database from any branch (HIR-265). That path never migrates.

Does NOT: define queries for jobs or skills (those live with the code that needs them),
roll migrations back, or support any database other than SQLite.

Invariants: a migration file is applied at most once; applied versions are recorded
in schema_migrations; migration files are never edited after they are committed —
changes go in a new numbered file. That last one is enforced by
tests/test_migration_immutability.py, against the fingerprints in
tests/fixtures/migration_sha256.json; a new migration is recorded there with
`uv run python scripts/record_migration_hashes.py`.
"""

import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
LOCK_WAIT_S = 60  # how long a write waits for another process's write (see `connect`)
_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")

# A job retired as a copy of another (HIR-591, migration 038) stays in `job` with
# `duplicate_of` pointing to the kept job so nothing is deleted, but counts nowhere.
# One shared rule for every reader (HIR-678).
LIVE_JOB = "duplicate_of IS NULL"


def live_job_clause(alias: str = "j") -> str:
    """SQL fragment true when the job row is live (not retired as a copy of another).
    Pass `alias=""` for an unaliased `FROM job` query."""
    return f"{alias}.{LIVE_JOB}" if alias else LIVE_JOB


def connect(
    path: str | Path, same_thread: bool = True, *, setup_wal: bool = True
) -> sqlite3.Connection:
    """same_thread=False is for the HTTP layer, where a request's connection is opened and
    closed on different threadpool threads but never used concurrently.

    A write waits up to LOCK_WAIT_S for another process's write to finish, instead of
    SQLite's default 5 s. On 8 Dec a deploy held the database for longer than that while
    the US poll was storing postings; the poll stopped with "database is locked" before
    reading anything, and that day's US postings showed "not read yet" until the next run."""
    conn = sqlite3.connect(path, check_same_thread=same_thread, timeout=LOCK_WAIT_S)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if setup_wal:
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def connect_readonly(path: str | Path, same_thread: bool = True) -> sqlite3.Connection:
    """Open an existing database so that nothing can be written through the connection.

    SQLite's own `mode=ro`: every write is refused by the database engine, and a missing
    file is an error instead of a new empty database. No `journal_mode` pragma either,
    because setting it is itself a write. Callers never run `migrate` on this connection
    (it would fail): a command that only reads must not record a branch's unmerged
    migration as applied (HIR-265). same_thread=False as for `connect`: the MCP tools open
    and close their connection on different threadpool threads (HIR-501)."""
    conn = sqlite3.connect(
        f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=same_thread
    )
    conn.row_factory = sqlite3.Row
    return conn


_connect_readonly_default = connect_readonly
_ro_local = threading.local()


@contextmanager
def readonly(path: str | Path):
    """One persistent read-only connection per thread, keyed by (resolved path, inode) so a
    replaced database file reopens cleanly. Tuned with in-memory temp tables, 64 MB mmap,
    and a 16 MB page cache. Delegates to `connect_readonly` when tests monkeypatch it."""
    if connect_readonly is not _connect_readonly_default:
        c = connect_readonly(path, same_thread=False)
        try:
            yield c
        finally:
            c.close()
        return
    resolved = os.fspath(Path(path).resolve())
    try:
        ident = (resolved, os.stat(resolved).st_ino)
    except FileNotFoundError:
        c = _connect_readonly_default(path, same_thread=False)
        try:
            yield c
        finally:
            c.close()
        return
    conns = getattr(_ro_local, "conns", None)
    if conns is None:
        conns = _ro_local.conns = {}
    conn = conns.get(ident)
    if conn is None:
        for key in [k for k in conns if k[0] == resolved]:
            conns.pop(key).close()
        conn = _connect_readonly_default(resolved, same_thread=True)
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA mmap_size = 67108864")
        conn.execute("PRAGMA cache_size = -16000")
        conns[ident] = conn
    try:
        yield conn
    except sqlite3.Error:
        bad = conns.pop(ident, None)
        if bad is not None:
            bad.close()
        raise


def pending_migrations(
    applied: set[int], migrations_dir: Path = MIGRATIONS_DIR
) -> list[tuple[int, Path]]:
    """Pure: which migration files still need applying, in order.

    Two files sharing a version is an error even when that version is already applied:
    otherwise a server that applied one of them would silently skip the other (HIR-499)."""
    by_version: dict[int, list[Path]] = {}
    for p in sorted(migrations_dir.glob("*.sql")):
        m = _NAME.match(p.name)
        if not m:
            raise ValueError(f"bad migration filename: {p.name}")
        by_version.setdefault(int(m.group(1)), []).append(p)
    for version, paths in by_version.items():
        if len(paths) > 1:
            names = ", ".join(p.name for p in paths)
            raise ValueError(f"duplicate migration version {version:03d}: {names}")
    return [(v, paths[0]) for v, paths in sorted(by_version.items()) if v not in applied]


def _is_applied(conn: sqlite3.Connection, version: int) -> bool:
    return (
        conn.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (version,)).fetchone()
        is not None
    )


def migrate(conn: sqlite3.Connection, migrations_dir: Path = MIGRATIONS_DIR) -> list[int]:
    """Apply the pending migrations; return the versions this call applied.

    Safe when two connections run it at once (HIR-757): both may read a version as pending,
    but only one commits it. The other's transaction always fails — on the migration itself
    ("duplicate column") or, failing that, on the bookkeeping row's primary key — and is
    rolled back whole; it then sees the version recorded and carries on.

    Each migration takes the write lock before its first statement (`BEGIN IMMEDIATE`), so
    it waits up to LOCK_WAIT_S for any other writer. With a plain `BEGIN`, a migration that
    opened by updating `job` failed at once with "database is locked" (HIR-900): the
    full-text index's triggers made SQLite read first and then refuse to upgrade that read
    to a write once another writer had committed, without waiting."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)")
    applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    done = []
    for version, path in pending_migrations(applied, migrations_dir):
        # One script so the schema change and its bookkeeping row commit together or not at all.
        script = f"BEGIN IMMEDIATE;\n{path.read_text()}\nINSERT INTO schema_migrations (version) VALUES ({version});\nCOMMIT;"
        try:
            conn.executescript(script)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if _is_applied(conn, version):
                continue  # another connection applied it first
            raise
        done.append(version)
    return done
