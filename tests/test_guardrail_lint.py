"""Unit tests for the deterministic guardrail linter (scripts/guardrail_lint.py, HIR-1260)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "guardrail_lint", ROOT / "scripts" / "guardrail_lint.py"
)
gl = importlib.util.module_from_spec(_spec)
sys.modules["guardrail_lint"] = gl
_spec.loader.exec_module(gl)


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# --- HR001: Case-insensitive short country tokens -------------------------------------------


@pytest.mark.parametrize(
    "code",
    [
        'import re\nP = re.compile(r"\\bUS\\b", re.I)\n',
        'import re\nP = re.compile(r"\\b(?:U\\.S\\.|USA)\\b", re.IGNORECASE)\n',
        'import re\nP = re.compile(r"\\bUK\\b", flags=re.I | re.M)\n',
    ],
)
def test_hr001_catches_unguarded_short_country_tokens(tmp_path, code):
    _write(tmp_path, "app/sample.py", code)
    findings = gl.lint_repo(root=tmp_path)
    assert len(findings) == 1
    assert findings[0].rule == "HR001"
    assert findings[0].path == "app/sample.py"
    assert "(?-i:" in findings[0].fix


@pytest.mark.parametrize(
    "code",
    [
        'import re\nP = re.compile(r"\\b(?-i:US|U\\.S\\.|USA|UK)\\b", re.I)\n',
        'import re\nP = re.compile(r"\\bUS\\b")\n',
        'import re\nP = re.compile(r"\\b(?:focus|status|custom|ukulele)\\b", re.I)\n',
        'import re\nP = re.compile(r"\\bUS\\b", re.I)  # guardrail: allow HR001: intentional test\n',
        'import re\nP = re.compile(r"(?-i)\\bUS\\b", re.I)\n',
    ],
)
def test_hr001_allows_guarded_or_case_sensitive_or_unrelated_patterns(tmp_path, code):
    _write(tmp_path, "app/sample.py", code)
    assert gl.lint_repo(root=tmp_path) == []


# --- HR002: Module import boundaries --------------------------------------------------------


@pytest.mark.parametrize(
    "code",
    [
        "import scripts.eval_gate\n",
        "from tools import helper\n",
        "def run():\n    import scripts.rules_gate\n",
    ],
)
def test_hr002_forbids_app_importing_scripts_or_tools(tmp_path, code):
    _write(tmp_path, "app/bad.py", code)
    findings = gl.lint_repo(root=tmp_path)
    assert len(findings) == 1
    assert findings[0].rule == "HR002"
    assert findings[0].path == "app/bad.py"


def test_hr002_catches_top_level_circular_imports(tmp_path):
    _write(tmp_path, "app/__init__.py", "")
    _write(tmp_path, "app/alpha.py", "from app import beta\n")
    _write(tmp_path, "app/beta.py", "import app.alpha\n")
    findings = gl.lint_repo(root=tmp_path)
    assert len(findings) == 1
    assert findings[0].rule == "HR002"
    assert "circular import" in findings[0].message
    assert "app.alpha -> app.beta -> app.alpha" in findings[0].message


def test_hr002_allows_type_checking_and_deferred_imports(tmp_path):
    _write(tmp_path, "app/__init__.py", "")
    _write(
        tmp_path,
        "app/alpha.py",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app import beta\n",
    )
    _write(
        tmp_path,
        "app/beta.py",
        "from app import alpha\ndef use():\n    import app.alpha\n",
    )
    assert gl.lint_repo(root=tmp_path) == []


# --- HR003: Raw setTimeout in web/src/ ------------------------------------------------------


def test_hr003_catches_raw_settimeout_in_ui_component(tmp_path):
    _write(
        tmp_path,
        "web/src/Panel.jsx",
        "export function Panel() {\n  setTimeout(() => {}, 100);\n}\n",
    )
    findings = gl.lint_repo(root=tmp_path)
    assert len(findings) == 1
    assert findings[0].rule == "HR003"
    assert findings[0].path == "web/src/Panel.jsx"
    assert findings[0].line == 2


def test_hr003_allows_approved_helpers_tests_comments_and_inline_allow(tmp_path):
    _write(
        tmp_path,
        "web/src/api.js",
        "export const wait = (ms) => new Promise((r) => setTimeout(r, ms));\n",
    )
    _write(
        tmp_path,
        "web/src/accountSync.js",
        "export const retry = () => setTimeout(() => {}, 500);\n",
    )
    _write(tmp_path, "web/src/Panel.test.js", "setTimeout(() => {}, 10);\n")
    _write(
        tmp_path,
        "web/src/Clean.jsx",
        (
            "// setTimeout(() => {}, 10)\n"
            "/* setTimeout(() => {}, 10) */\n"
            "const t = setTimeout(() => {}, 250); // guardrail: allow HR003: debounce\n"
        ),
    )
    assert gl.lint_repo(root=tmp_path) == []


# --- HR004: SQLite non-atomic check-then-write ----------------------------------------------


@pytest.mark.parametrize("table", gl.HR004_TABLES)
def test_hr004_catches_check_then_write_without_begin_immediate(tmp_path, table):
    _write(
        tmp_path,
        "app/limiter.py",
        (
            "def consume(conn, key):\n"
            f'    row = conn.execute("SELECT n FROM {table} WHERE k = ?", (key,)).fetchone()\n'
            f'    conn.execute("INSERT INTO {table} (k, n) VALUES (?, ?)", (key, 1))\n'
        ),
    )
    findings = gl.lint_repo(root=tmp_path)
    assert len(findings) == 1
    assert findings[0].rule == "HR004"
    assert table in findings[0].message
    assert "BEGIN IMMEDIATE" in findings[0].fix


def test_hr004_allows_begin_immediate_read_only_and_allow_comment(tmp_path):
    _write(
        tmp_path,
        "app/limiter_ok.py",
        (
            "def consume_atomic(conn, key):\n"
            '    conn.execute("BEGIN IMMEDIATE")\n'
            '    conn.execute("SELECT n FROM rate_limit WHERE k = ?", (key,))\n'
            '    conn.execute("UPDATE rate_limit SET n = n + 1 WHERE k = ?", (key,))\n'
            '    conn.execute("COMMIT")\n'
            "\n"
            "def peek_only(conn, key):\n"
            '    return conn.execute("SELECT n FROM sign_in_limit WHERE k = ?", (key,)).fetchone()\n'
            "\n"
            "def consume_exempt(conn, key):  # guardrail: allow HR004: single-writer batch\n"
            '    conn.execute("SELECT n FROM shared_counts WHERE k = ?", (key,))\n'
            '    conn.execute("UPDATE shared_counts SET n = n + 1 WHERE k = ?", (key,))\n'
        ),
    )
    assert gl.lint_repo(root=tmp_path) == []


def test_hr004_catches_stripped_begin_immediate_on_real_bucket_and_sentry_tables(tmp_path):
    """Regression: stripping BEGIN IMMEDIATE from real app/ tables (bucket, sentry_hook_issue)
    must trip HR004."""
    _write(
        tmp_path,
        "app/mcp_copy.py",
        (
            "def take(c, kind, name, tokens, now):\n"
            '    row = c.execute("SELECT tokens, at FROM bucket WHERE kind = ? AND who = ?", (kind, name)).fetchone()\n'
            '    c.execute("INSERT OR REPLACE INTO bucket (kind, who, tokens, at) VALUES (?, ?, ?, ?)", (kind, name, tokens, now))\n'
        ),
    )
    _write(
        tmp_path,
        "app/sentry_copy.py",
        (
            "def take_pending(c, now):\n"
            '    rows = c.execute("SELECT issue_id FROM sentry_hook_issue WHERE fired_at IS NULL").fetchall()\n'
            '    c.execute("UPDATE sentry_hook_issue SET fired_at = ? WHERE fired_at IS NULL", (now,))\n'
        ),
    )
    findings = gl.lint_repo(root=tmp_path)
    assert len(findings) == 2
    assert {f.rule for f in findings} == {"HR004"}
    assert any("bucket" in f.message for f in findings)
    assert any("sentry_hook_issue" in f.message for f in findings)


@pytest.mark.parametrize(
    ("rel_path", "expected_table"),
    [
        ("app/mcp_server.py", "bucket"),
        ("app/sentry_hook.py", "sentry_hook_issue"),
        ("app/langsmith_live.py", "sent"),
        ("app/accounts.py", "login_token"),
    ],
)
def test_hr004_mutation_stripping_begin_immediate_catches_all_four_real_files(
    tmp_path, rel_path, expected_table
):
    """Mutation regression: stripping BEGIN IMMEDIATE from copies of all 4 real rate-limit /
    shared-state modules in app/ must trip HR004 on each file."""
    original = (ROOT / rel_path).read_text(encoding="utf-8")
    assert "BEGIN IMMEDIATE" in original, f"expected BEGIN IMMEDIATE in {rel_path}"
    mutated = original.replace("BEGIN IMMEDIATE", "BEGIN DEFERRED")
    copy_path = _write(tmp_path, rel_path, mutated)

    findings = gl.check_hr004([copy_path], root=tmp_path)
    assert findings, f"HR004 failed to catch stripped BEGIN IMMEDIATE in {rel_path}"
    assert all(f.rule == "HR004" for f in findings)
    assert any(expected_table in f.message for f in findings), findings


def test_hr004_module_level_sql_constants_do_not_false_positive_when_fn_uses_begin_immediate(
    tmp_path,
):
    _write(
        tmp_path,
        "app/const_limiter.py",
        (
            'READ_SQL = "SELECT n FROM rate_limit WHERE k = ?"\n'
            'WRITE_SQL: str = "INSERT INTO rate_limit (k, n) VALUES (?, ?)"\n'
            "\n"
            "def consume(conn, key):\n"
            '    conn.execute("BEGIN IMMEDIATE")\n'
            "    conn.execute(READ_SQL, (key,))\n"
            "    conn.execute(WRITE_SQL, (key, 1))\n"
            '    conn.execute("COMMIT")\n'
        ),
    )
    assert gl.lint_repo(root=tmp_path) == []


def test_hr004_inline_allow_on_helper_call_line_suppresses_finding(tmp_path):
    _write(
        tmp_path,
        "app/helper_allow.py",
        (
            "def read_count(conn, key):\n"
            '    return conn.execute("SELECT n FROM rate_limit WHERE k = ?", (key,)).fetchone()\n'
            "\n"
            "def write_count(conn, key):\n"
            '    conn.execute("INSERT INTO rate_limit (k, n) VALUES (?, ?)", (key, 1))\n'
            "\n"
            "def caller(conn, key):\n"
            "    read_count(conn, key)\n"
            "    write_count(conn, key)  # guardrail: allow HR004: caller holds external lock\n"
        ),
    )
    assert gl.lint_repo(root=tmp_path) == []


# --- CLI and full repository check ----------------------------------------------------------


def test_cli_paths_and_json_output(tmp_path, capsys):
    bad = _write(tmp_path, "app/bad.py", 'import re\nP = re.compile(r"\\bUS\\b", re.I)\n')
    good = _write(tmp_path, "app/good.py", 'import re\nP = re.compile(r"\\b(?-i:US)\\b", re.I)\n')

    rc_good = gl.main(["--root", str(tmp_path), "--paths", str(good)])
    assert rc_good == 0
    assert "0 violations" in capsys.readouterr().out

    rc_bad = gl.main(["--root", str(tmp_path), "--paths", str(bad), "--json"])
    assert rc_bad == 1
    payload = json.loads(capsys.readouterr().out)
    assert len(payload) == 1
    assert payload[0]["rule"] == "HR001"
    assert payload[0]["path"] == "app/bad.py"


def test_repository_passes_guardrail_lint_cleanly():
    assert gl.lint_repo(root=ROOT) == []
