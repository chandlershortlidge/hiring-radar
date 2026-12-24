"""Test-wide guarantees.

Two of them. No test ever logs in to the server: `check` ends by copying the check log
there (app/send_checks.py, HIR-294), and on a Mac with gcloud a CLI test of `check` would
do it for real, so the switch is off for every test.

And no test ever reaches LangSmith. scripts/run_eval.py and app/__main__.py load `.env` at
import, and in a worktree the main checkout's `.env` after it (app/env.py, HIR-299), so a
developer's real LANGSMITH_API_KEY is in the environment while the suite runs, whichever of
the two files holds it, and app/langsmith_eval.enabled() would say yes — a mocked eval test
then uploads its fixture Goldens and opens an experiment in the real account. That
happened once while HIR-78 was being built. Unsetting the key before every test, after all
imports and so after both files were read, makes the
issue's "no test sends anything to LangSmith" an environment guarantee rather than
something each new test has to remember.

Property tests (HIR-333) get their inputs from Hypothesis, and the profile chosen here says
how. The default, "ci", is derandomized: a fixed seed, so every run and every pull request
tries the same 200 inputs per property and no PR goes red on a bug it did not cause. The
"sweep" profile is the by-hand search for new failures: 2000 random inputs per property,
different every run. Pick it with HYPOTHESIS_PROFILE=sweep (AGENTS.md "Running and
testing"). Neither sets a per-input deadline: a slow CI machine is not a failed property.
"""

import os
import sqlite3
import threading
from pathlib import Path

import pytest
from hypothesis import settings

from app import db as _db

settings.register_profile("ci", derandomize=True, max_examples=50, deadline=None)
settings.register_profile("nightly", derandomize=False, max_examples=500, deadline=None)
settings.register_profile("sweep", derandomize=False, max_examples=2000, deadline=None)
_fuzz_profile = (
    "nightly"
    if os.environ.get("HR_FUZZ_PROFILE") == "nightly"
    else os.environ.get("HYPOTHESIS_PROFILE", "ci")
)
settings.load_profile(_fuzz_profile)

# Test-only SQLite speedup (HIR-1290): production app/db.py keeps default synchronous=FULL
# and runs every migration transaction on disk, but 146 test files create fresh tmp_path DBs
# and pay ~59 fsyncs per DB. Here we keep WAL mode, foreign keys, triggers and schema intact
# while turning off crash-recovery fsyncs on ephemeral test files and populating empty fresh
# DBs from one per-process migrated in-memory template via SQLite's backup API. Custom
# migration folders, monkeypatched pending_migrations, partial/non-empty DBs and open
# transactions still run the real db.migrate().
_ORIG_CONNECT = _db.connect
_ORIG_MIGRATE = _db.migrate
_ORIG_PENDING_MIGRATIONS = _db.pending_migrations
_ORIG_MIGRATIONS_DIR = _db.MIGRATIONS_DIR
_TEMPLATE_LOCK = threading.Lock()
_TEMPLATE_CONN: sqlite3.Connection | None = None
_TEMPLATE_VERSIONS: tuple[int, ...] = ()


def _migrated_template() -> tuple[sqlite3.Connection, list[int]]:
    global _TEMPLATE_CONN, _TEMPLATE_VERSIONS
    if _TEMPLATE_CONN is None:
        conn = _ORIG_CONNECT(":memory:", same_thread=False, setup_wal=False)
        versions = _ORIG_MIGRATE(conn, _ORIG_MIGRATIONS_DIR)
        conn.commit()
        _TEMPLATE_CONN = conn
        _TEMPLATE_VERSIONS = tuple(versions)
    return _TEMPLATE_CONN, list(_TEMPLATE_VERSIONS)


def _fast_test_connect(
    path: str | Path, same_thread: bool = True, *, setup_wal: bool = True
) -> sqlite3.Connection:
    if str(path) == ":memory:":
        return _ORIG_CONNECT(path, same_thread=same_thread, setup_wal=setup_wal)
    conn = _ORIG_CONNECT(path, same_thread=same_thread, setup_wal=False)
    # Set synchronous=OFF before enabling WAL so the initial WAL header write skips fsync.
    conn.execute("PRAGMA synchronous = OFF")
    if setup_wal:
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _fast_test_migrate(
    conn: sqlite3.Connection, migrations_dir: Path = _ORIG_MIGRATIONS_DIR
) -> list[int]:
    if (
        migrations_dir == _ORIG_MIGRATIONS_DIR
        and _db.MIGRATIONS_DIR == _ORIG_MIGRATIONS_DIR
        and _db.pending_migrations is _ORIG_PENDING_MIGRATIONS
        and not conn.in_transaction
    ):
        has_objects = conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        if has_objects is None:
            with _TEMPLATE_LOCK:
                template, versions = _migrated_template()
                template.backup(conn)
            return versions
    return _ORIG_MIGRATE(conn, migrations_dir)


_db.connect = _fast_test_connect
_db.migrate = _fast_test_migrate

LANGSMITH_VARS = (
    "LANGSMITH_API_KEY",
    "LANGSMITH_TRACING",
    "LANGCHAIN_API_KEY",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_PROJECT",
    "LANGCHAIN_PROJECT",
)


@pytest.fixture(autouse=True)
def no_langsmith(monkeypatch):
    for var in LANGSMITH_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


@pytest.fixture(autouse=True)
def own_full_text_dir(monkeypatch, tmp_path_factory):
    """The full-text searches' kept answers and request ledger (HIR-667), never the real ones."""
    monkeypatch.setenv("HIRING_RADAR_FULL_TEXT_DIR", str(tmp_path_factory.mktemp("full-text")))


@pytest.fixture(autouse=True)
def own_mcp_limit_dir(monkeypatch, tmp_path_factory):
    """The MCP rate limit's shared counts (HIR-933), never in the machine's /dev/shm."""
    monkeypatch.setenv("HIRING_RADAR_MCP_LIMIT_DIR", str(tmp_path_factory.mktemp("mcp-limit")))


@pytest.fixture(autouse=True)
def no_sending_checks(monkeypatch):
    monkeypatch.setenv("HIRING_RADAR_SEND_CHECKS", "0")


@pytest.fixture(autouse=True)
def own_langsmith_budget(monkeypatch, tmp_path_factory):
    """The month's LangSmith trace count (HIR-724), never the real one beside data/."""
    path = tmp_path_factory.mktemp("langsmith-budget") / "langsmith-traces.db"
    monkeypatch.setenv("LANGSMITH_BUDGET_FILE", str(path))
