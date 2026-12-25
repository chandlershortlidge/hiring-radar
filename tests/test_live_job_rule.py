"""Tests for the shared live-job rule (HIR-678).

Covers all five Done-when items:
1. A never-read retired copy is not in the extraction reading queue.
2. Cost estimates (`reread_queue_size`, `stored_postings`, `reread_cost.estimate`) exclude retired copies.
3. Admin `job_detail(..., include_incubating=True)` reports a retired copy as "closed" (never "open"),
   sharing the open/closed rule with `open_clause`.
4. `backfill_places.backfill` skips retired copies (they gain no places).
5. Structural query-guard test over every `SELECT ... FROM/JOIN job` in `app/`, plus unit tests
   verifying that the guard fails when a new query omits the shared live-job rule.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from app import backfill_places, db, pipeline, queries, reread_cost
from app.repair import merge_jobs

NOW = "2026-12-23T10:00:00Z"
RECENT = "2026-12-23T09:00:00Z"
APP_DIR = Path(__file__).resolve().parent.parent / "app"


def _make_db(tmp_path):
    conn = db.connect(tmp_path / "live_job.db")
    db.migrate(conn)
    return conn


def _insert_job(
    conn,
    *,
    company: str = "Acme AI",
    title: str = "ML Engineer",
    city: str | None = "Berlin",
    location_raw: str | None = "Berlin, Germany",
    family: str = "ml-engineer",
    description_text: str = "Build production ML systems in Python and PyTorch. " * 10,
    extracted_version: str | None = None,
    duplicate_of: int | None = None,
    source: str = "greenhouse",
    source_job_id: str | None = None,
    seen: str = RECENT,
    add_place: bool = True,
) -> int:
    cur = conn.execute(
        "INSERT INTO job (company, title, city, location_raw, family, description_text,"
        " first_seen, last_seen, extracted_version, duplicate_of)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            company,
            title,
            city,
            location_raw,
            family,
            description_text,
            seen,
            seen,
            extracted_version,
            duplicate_of,
        ),
    )
    job_id = cur.lastrowid
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            job_id,
            source,
            source_job_id or f"src-{job_id}",
            f"https://boards.greenhouse.io/acme/jobs/{job_id}",
            seen,
            seen,
        ),
    )
    if add_place and city:
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, city)
        )
    conn.commit()
    return job_id


# --- 1. Reading queue --------------------------------------------------------------------


def test_never_read_retired_copy_not_in_reading_queue(tmp_path):
    """Done-when #1: one live job + one never-read retired copy -> queue holds only the live job."""
    conn = _make_db(tmp_path)
    live_id = _insert_job(conn, extracted_version=None)
    retired_id = _insert_job(conn, extracted_version=None, duplicate_of=live_id)

    queued = [r["id"] for r in pipeline.jobs_needing_extraction(conn, "v1", now=NOW)]
    assert queued == [live_id]
    assert retired_id not in queued
    assert pipeline.pending_count(conn, "v1", now=NOW) == 1
    assert [r["id"] for r in pipeline.pending_jobs(conn, "v1", now=NOW)] == [live_id]


def test_stale_read_retired_copy_not_in_reading_queue(tmp_path):
    """A retired copy stamped with an older version is also excluded from queue and skip counts."""
    conn = _make_db(tmp_path)
    live_id = _insert_job(conn, extracted_version="v0")
    _insert_job(conn, extracted_version="v0", duplicate_of=live_id)

    queued = [r["id"] for r in pipeline.jobs_needing_extraction(conn, "v1", now=NOW)]
    assert queued == [live_id]
    assert pipeline.closed_reread_skips(conn, "v1", now=NOW) == 0


# --- 2. Cost estimates -------------------------------------------------------------------


def test_cost_estimates_exclude_retired_copies(tmp_path):
    """Done-when #2: one live job + one never-read retired copy -> cost counts say 1."""
    conn = _make_db(tmp_path)
    live_id = _insert_job(conn, extracted_version=None)
    _insert_job(conn, extracted_version=None, duplicate_of=live_id)

    assert pipeline.reread_queue_size(conn, now=NOW) == 1
    assert reread_cost.stored_postings(conn) == 1

    est = reread_cost.reread_cost(conn, now=NOW)
    assert est.jobs == 1
    assert est.stored_jobs == 1


# --- 3. Open/closed status on admin job page ---------------------------------------------


def test_admin_job_detail_reports_retired_copy_as_closed(tmp_path):
    """Done-when #3: admin view job_detail(..., include_incubating=True) reports a retired
    copy as 'closed' (never 'open'), even with fresh feed sightings."""
    conn = _make_db(tmp_path)
    live_id = _insert_job(conn, extracted_version=None)
    retired_id = _insert_job(conn, extracted_version=None, duplicate_of=live_id)

    live_detail = queries.job_detail(conn, live_id, NOW, include_incubating=True)
    retired_admin = queries.job_detail(conn, retired_id, NOW, include_incubating=True)
    retired_public = queries.job_detail(conn, retired_id, NOW, include_incubating=False)

    assert live_detail is not None
    assert live_detail["status"] == "open"
    assert retired_admin is not None
    assert retired_admin["status"] == "closed"
    assert retired_public is None


def test_open_clause_and_status_agree_on_retired_copy(tmp_path):
    """open_clause (SQL) and _status (Python) both treat a retired copy as closed."""
    conn = _make_db(tmp_path)
    live_id = _insert_job(conn)
    retired_id = _insert_job(conn, duplicate_of=live_id)

    clause, params = queries.open_clause(NOW)
    sql_open = {r["id"] for r in conn.execute(f"SELECT j.id FROM job j WHERE {clause}", params)}
    assert sql_open == {live_id}

    for jid, expected in ((live_id, "open"), (retired_id, "closed")):
        row = conn.execute(
            "SELECT id, last_seen, duplicate_of FROM job WHERE id = ?", (jid,)
        ).fetchone()
        sources = conn.execute(
            "SELECT source, last_seen FROM job_source WHERE job_id = ?", (jid,)
        ).fetchall()
        assert queries._status(row, NOW, sources) == expected


# --- 4. Place backfill -------------------------------------------------------------------


def test_backfill_places_skips_retired_copies(tmp_path):
    """Done-when #4: backfill_places over a retired copy gains no places."""
    conn = _make_db(tmp_path)
    live_id = _insert_job(conn, location_raw="Berlin, Munich", add_place=True)
    retired_id = _insert_job(conn, location_raw="Berlin, Munich", add_place=True)
    merge_jobs(conn, keep=live_id, drop=retired_id, retire=True)

    # Confirm retirement emptied the retired copy's places.
    assert (
        conn.execute("SELECT place FROM job_place WHERE job_id = ?", (retired_id,)).fetchall() == []
    )

    result = backfill_places.backfill(conn, apply=True)

    gained_ids = {g.job_id for g in result.gains}
    assert live_id in gained_ids
    assert retired_id not in gained_ids
    assert (
        conn.execute("SELECT place FROM job_place WHERE job_id = ?", (retired_id,)).fetchall() == []
    )


# --- 5. Structural query guard -----------------------------------------------------------

_JOB_SELECT = re.compile(r"\bSELECT\b.*?\b(?:FROM|JOIN)\s+job\b", re.IGNORECASE | re.DOTALL)

# Symbols that enforce the shared live-job rule (app.db.LIVE_JOB / live_job_clause) directly
# or transitively via a shared WHERE-clause builder.
_GUARD_SYMBOLS = frozenset(
    {
        "LIVE_JOB",
        "live_job_clause",
        "_NOT_RETIRED",
        "open_clause",
        "public_clause",
        "reread_window_clause",
        "_pending_clause",
        "_pending_where",
        "_job_list_clause",
        "_job_clause",
        "_window_clause",
        "job_clause",
        "_LIST_SELECT",
    }
)

# Files whose queries are all audited/filtered centrally (app/invariants.py strips
# `retired_ids(conn)` from every invariant check; see its module docstring).
_ALLOWLISTED_FILES: dict[str, str] = {
    "app/invariants.py": "strips retired_ids(conn) centrally across all invariant checks",
}

# Explicit allowlist of (relpath, function_name) pairs that intentionally query `job`
# without the shared live-job rule (lookup by primary key, dedup/retirement itself,
# LEFT JOIN display helpers, or historical audit/repair tools).
_ALLOWLISTED_FUNCTIONS: dict[tuple[str, str], str] = {
    # Lookup by primary key or explicit id set
    ("app/account_data.py", "kept_job"): "follows duplicate_of chain by job id",
    ("app/check.py", "_found"): "lookup by job_id for check output",
    ("app/check.py", "miss_fields"): "lookup by job_id for miss report",
    ("app/full_text.py", "restore"): "lookup by job_id when restoring full text",
    ("app/ingest.py", "_listed_beside"): "lookup by job_id for dedup log",
    ("app/ingest.py", "ingest_one"): "lookup by job_id after ingest/merge",
    ("app/pipeline.py", "_apply_batch_results"): "lookup by job_id to verify batch input hash",
    ("app/pipeline.py", "_count_blank_read"): "lookup by job_id after blank read",
    ("app/pipeline.py", "_drop_job"): "lookup by job_id before dropping blank job",
    ("app/pipeline.py", "_job_input_matches"): "lookup by job_id to verify extraction input hash",
    ("app/pipeline.py", "_record_blank_read"): "lookup by job_id while recording blank read",
    ("app/pipeline.py", "store_extraction"): "lookup by job_id while storing extraction",
    ("app/queries.py", "job_detail"): (
        "lookup by job_id; public path gated by is_public, admin path marks retired copy closed via _status"
    ),
    ("app/redteam.py", "stored_text"): "lookup by job_id for redteam harness",
    ("app/repair.py", "merge_jobs"): "retirement/merge operation itself by id",
    # Dedup & retirement machinery (intentionally reads duplicate_of directly)
    ("app/ingest.py", "_candidates"): "dedup reads retired copies to fold reposts onto kept job",
    ("app/ingest.py", "_fresh"): "dedup reads duplicate_of to map folded copies",
    ("app/ingest.py", "_shown_company"): "filters duplicate_of IS NULL inline for company name",
    ("app/repair.py", "_merge_if_duplicate"): "dedup helper filtering duplicate_of IS NULL inline",
    ("app/check.py", "best_text_match"): "filters duplicate_of IS NULL inline",
    ("app/employer.py", "_employer_names"): "filters duplicate_of IS NULL when column exists",
    ("app/full_text.py", "stored_postings"): "filters duplicate_of IS NULL inline",
    # LEFT JOIN enrichment for non-job tables
    ("app/flags.py", "open_flags"): "LEFT JOIN job for user-submitted flag display",
    ("app/misses.py", "records"): "LEFT JOIN job for url_check miss display",
    ("app/send_checks.py", "outgoing"): "LEFT JOIN job for outgoing url_check display",
    # Historical / admin / repair / diagnostic queries
    ("app/__main__.py", "cmd_markup_postings"): "CLI diagnostic scanning stored descriptions",
    ("app/__main__.py", "cmd_stats"): "CLI raw table stats by city",
    ("app/admin.py", "_track_sources"): "admin overview source count per track",
    ("app/admin.py", "week_volume"): "admin weekly ingest volume report",
    ("app/check.py", "job_coverage"): "feed coverage audit across stored jobs",
    ("app/pipeline.py", "unlogged_extractions"): "audit of historical unlogged extractions",
    ("app/repair.py", "repair_companies"): "backfill repair over blank-company rows",
    ("app/repair.py", "repair_titles"): "backfill repair over stored job titles",
    ("app/sample.py", "unread"): "labelling sampler over unread postings",
}


def _flatten_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                parts.append("{" + ast.unparse(value.value) + "}")
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _flatten_str(node.left), _flatten_str(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _func_uses_guard(func_node: ast.AST | None) -> bool:
    if func_node is None:
        return False
    for node in ast.walk(func_node):
        if isinstance(node, ast.Name) and node.id in _GUARD_SYMBOLS:
            return True
        if isinstance(node, ast.Attribute) and node.attr in _GUARD_SYMBOLS:
            return True
    return False


def find_unguarded_job_queries(
    source: str,
    relpath: str,
    *,
    allowlisted_files: dict[str, str] = _ALLOWLISTED_FILES,
    allowlisted_functions: dict[tuple[str, str], str] = _ALLOWLISTED_FUNCTIONS,
) -> tuple[list[tuple[str, str, int, str]], set[tuple[str, str]]]:
    """Scan Python `source` for `SELECT ... FROM/JOIN job` queries that do not reference
    the shared live-job rule. Returns `(violations, used_allowlist_keys)`."""
    if relpath in allowlisted_files:
        return [], set()

    tree = ast.parse(source, filename=relpath)
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    def enclosing_func(node: ast.AST) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        cur = node
        while cur in parents:
            cur = parents[cur]
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return cur
        return None

    violations: list[tuple[str, str, int, str]] = []
    used_allowlist: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        text = _flatten_str(node)
        if text is None:
            continue
        parent = parents.get(node)
        if parent is not None and _flatten_str(parent) is not None:
            continue
        # Skip docstrings
        if isinstance(parent, ast.Expr):
            owner = parents.get(parent)
            if (
                isinstance(owner, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and owner.body
                and owner.body[0] is parent
            ):
                continue
        if not _JOB_SELECT.search(text):
            continue
        fn = enclosing_func(node)
        fn_name = fn.name if fn else "<module>"
        # Module-level SELECT column-list constant (e.g. queries._LIST_SELECT) is composed
        # with a WHERE clause by its callers, which are checked individually.
        if fn_name == "<module>" and isinstance(parent, ast.Assign):
            targets = [t.id for t in parent.targets if isinstance(t, ast.Name)]
            if any(t in _GUARD_SYMBOLS for t in targets):
                continue
        if _func_uses_guard(fn):
            continue
        key = (relpath, fn_name)
        if key in allowlisted_functions:
            used_allowlist.add(key)
            continue
        violations.append((relpath, fn_name, node.lineno, " ".join(text.split())[:100]))
    return violations, used_allowlist


def test_every_job_query_in_app_uses_live_job_rule_or_is_allowlisted():
    """Done-when #5: every `SELECT ... FROM/JOIN job` in `app/` must use the shared
    live-job rule (or a helper built on it) unless explicitly allowlisted."""
    all_violations: list[tuple[str, str, int, str]] = []
    used_allowlist: set[tuple[str, str]] = set()

    for path in sorted(APP_DIR.rglob("*.py")):
        relpath = path.relative_to(APP_DIR.parent).as_posix()
        violations, used = find_unguarded_job_queries(path.read_text(), relpath)
        all_violations.extend(violations)
        used_allowlist |= used

    assert not all_violations, (
        "Unguarded `SELECT ... FROM job` queries found (use app.db.LIVE_JOB / live_job_clause "
        "or add an explicit reason to _ALLOWLISTED_FUNCTIONS):\n"
        + "\n".join(f"  {p}:{ln} [{fn}] {sql}" for p, fn, ln, sql in all_violations)
    )

    stale = sorted(set(_ALLOWLISTED_FUNCTIONS) - used_allowlist)
    assert not stale, f"Stale entries in _ALLOWLISTED_FUNCTIONS: {stale}"


def test_query_guard_fails_when_new_from_job_query_omits_live_job_rule():
    """Done-when #5: verify the guard itself catches a new unguarded `FROM job` query,
    and accepts one that uses `LIVE_JOB` or `live_job_clause()`."""
    bad_source = """
def count_recent(conn):
    return conn.execute("SELECT count(*) FROM job WHERE company IS NOT NULL").fetchone()[0]
"""
    violations, _ = find_unguarded_job_queries(
        bad_source, "app/new_reader.py", allowlisted_files={}, allowlisted_functions={}
    )
    assert len(violations) == 1
    assert violations[0][:2] == ("app/new_reader.py", "count_recent")

    good_live_job = """
from app.db import LIVE_JOB

def count_recent(conn):
    return conn.execute(f"SELECT count(*) FROM job WHERE {LIVE_JOB}").fetchone()[0]
"""
    violations, _ = find_unguarded_job_queries(
        good_live_job, "app/new_reader.py", allowlisted_files={}, allowlisted_functions={}
    )
    assert violations == []

    good_clause = """
from app.db import live_job_clause

def count_recent(conn):
    return conn.execute(f"SELECT count(*) FROM job j WHERE {live_job_clause()}").fetchone()[0]
"""
    violations, _ = find_unguarded_job_queries(
        good_clause, "app/new_reader.py", allowlisted_files={}, allowlisted_functions={}
    )
    assert violations == []
