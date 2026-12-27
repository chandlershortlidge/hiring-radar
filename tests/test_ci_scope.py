"""Tests for scripts/ci_scope.py and its wiring in .github/workflows/ci.yml (HIR-1291)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from scripts import ci_scope

ROOT = Path(__file__).resolve().parent.parent
TARGET_RE = re.compile(r"^tests/test_[a-z0-9_]+\.py$")


def test_every_mapped_validation_test_exists_and_is_a_safe_test_path():
    all_targets = (
        {t for ts in ci_scope.EXACT_DOC_TESTS.values() for t in ts}
        | {t for ts in ci_scope.DIR_DOC_TESTS.values() for t in ts}
        | {t for ts in ci_scope.EXTRA_DOC_TESTS.values() for t in ts}
    )
    assert all_targets
    for target in sorted(all_targets):
        assert TARGET_RE.match(target), f"unexpected target path: {target}"
        assert (ROOT / target).is_file(), f"mapped test file missing: {target}"


@pytest.mark.parametrize(
    ("paths", "expected_targets"),
    [
        (["README.md"], ("tests/test_product_name.py",)),
        (
            ["decisions/2026-12-24-hir-1291-ci-fast-path.md"],
            ("tests/test_decisions.py",),
        ),
        (
            ["bug-memory/drafts/hir-443.md"],
            (
                "tests/test_bug_curator.py",
                "tests/test_bug_memory.py",
                "tests/test_bug_memory_match.py",
            ),
        ),
        (
            ["bug-memory/cases/2026-12-20-hir-912.md", "decisions/2026-12-20-hir-912-foo.md"],
            (
                "tests/test_bug_curator.py",
                "tests/test_bug_memory.py",
                "tests/test_bug_memory_match.py",
                "tests/test_decisions.py",
            ),
        ),
        (
            ["decisions/2026-12-04-hir-591-duplicates-retired-not-deleted.md"],
            ("tests/test_decisions.py", "tests/test_repair.py"),
        ),
        (
            ["docs/invariants.md"],
            ("tests/test_invariants.py", "tests/test_product_name.py"),
        ),
        (
            ["process/FEATURE_MAP.md"],
            ("tests/test_feature_map.py", "tests/test_model_agnostic_process.py"),
        ),
        (
            ["AGENTS.md"],
            ci_scope.EXACT_DOC_TESTS["AGENTS.md"],
        ),
        (
            ["deploy/README.md"],
            ci_scope.EXACT_DOC_TESTS["deploy/README.md"],
        ),
        (
            ["taxonomy/README.md"],
            ("tests/test_taxonomy.py",),
        ),
    ],
)
def test_docs_only_prs_fast_path_with_matching_validation_tests(paths, expected_targets):
    scope = ci_scope.classify(paths)
    assert scope.docs_only is True
    assert scope.pytest_targets == expected_targets


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["app/api.py"],
        ["README.md", "app/api.py"],
        ["bug-memory/playbook/by-category/foo.md", "scripts/review_eval/cases.json"],
        ["decisions/not-markdown.txt"],
        ["bug-memory/cases/note.json"],
        ["evals/LABELING.md"],  # path stop: must always run full CI
        [".claude/skills/work-issue/SKILL.md"],
        ["web/README.md"],
        ["web/src/App.jsx"],
        [".github/workflows/ci.yml"],
        ["config/github-protections.json"],
        ["taxonomy/skills.json"],
        ["scripts/ci_scope.py"],
        ["pyproject.toml"],
        ["docs/wireframes/01-home.png"],
        ["../README.md"],
        ["/README.md"],
        # Rename from a code file to a doc file (gh api emits both names)
        ["docs/moved.md", "app/moved.py"],
    ],
)
def test_non_doc_or_mixed_prs_always_run_full_ci(paths):
    scope = ci_scope.classify(paths)
    assert scope.docs_only is False
    assert scope.pytest_targets == ()


def test_missing_mapped_test_fails_safe_to_full_ci(tmp_path):
    scope = ci_scope.classify(["decisions/2026-12-24-hir-1-test.md"], root=tmp_path)
    assert scope.docs_only is False
    assert scope.pytest_targets == ()


def test_fetch_pr_paths_checks_changed_files_and_truncation(monkeypatch):
    import subprocess

    def fake_run(responses):
        it = iter(responses)

        def _run(_cmd, **_kw):
            rc, out, err = next(it)
            return subprocess.CompletedProcess([], rc, out, err)

        return _run

    # Normal rename: 1 changed file, returns both filename and previous_filename
    monkeypatch.setattr(
        ci_scope.subprocess,
        "run",
        fake_run(
            [
                (0, "1\n", ""),
                (0, '{"filename":"docs/new.md","previous_filename":"app/old.py"}\n', ""),
            ]
        ),
    )
    assert ci_scope.fetch_pr_paths("o/r", "1") == ["docs/new.md", "app/old.py"]

    # Truncated at 3,000-file REST cap -> fail safe (None)
    monkeypatch.setattr(ci_scope.subprocess, "run", fake_run([(0, "3000\n", "")]))
    assert ci_scope.fetch_pr_paths("o/r", "2") is None

    # Empty PR (0 changed files) -> fail safe (None)
    monkeypatch.setattr(ci_scope.subprocess, "run", fake_run([(0, "0\n", "")]))
    assert ci_scope.fetch_pr_paths("o/r", "3") is None

    # Count mismatch -> fail safe (None)
    monkeypatch.setattr(
        ci_scope.subprocess,
        "run",
        fake_run(
            [
                (0, "2\n", ""),
                (0, '{"filename":"README.md","previous_filename":null}\n', ""),
            ]
        ),
    )
    assert ci_scope.fetch_pr_paths("o/r", "4") is None


def test_cli_non_pr_event_always_runs_full_ci(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("fetch_pr_paths must not run on non-pull_request events")

    monkeypatch.setattr(ci_scope, "fetch_pr_paths", boom)
    out = tmp_path / "gh_out"
    rc = ci_scope.main(
        ["--event", "push", "--repo", "o/r", "--pr", "", "--github-output", str(out)]
    )
    assert rc == 0
    assert out.read_text() == "docs_only=false\npytest_targets=\n"


def test_cli_gh_api_failure_fails_safe_to_full_ci(tmp_path, monkeypatch):
    monkeypatch.setattr(ci_scope, "fetch_pr_paths", lambda _r, _p: None)
    out = tmp_path / "gh_out"
    rc = ci_scope.main(
        ["--event", "pull_request", "--repo", "o/r", "--pr", "123", "--github-output", str(out)]
    )
    assert rc == 0
    assert out.read_text() == "docs_only=false\npytest_targets=\n"


def test_cli_files_file_writes_github_output(tmp_path):
    files = tmp_path / "files.txt"
    files.write_text("bug-memory/drafts/hir-1.md\n", encoding="utf-8")
    out = tmp_path / "gh_out"
    rc = ci_scope.main(["--files-file", str(files), "--github-output", str(out)])
    assert rc == 0
    assert out.read_text() == (
        "docs_only=true\npytest_targets=tests/test_bug_curator.py "
        "tests/test_bug_memory.py tests/test_bug_memory_match.py\n"
    )


def test_ci_workflow_is_valid_yaml_and_preserves_required_check_names():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    jobs = wf["jobs"]
    assert jobs["test"]["name"] == "Python tests"
    assert jobs["build-web"]["name"] == "Frontend build"
    assert jobs["test-web"]["name"] == "Web tests"
    assert jobs["bench"]["name"] == "Test bench (known jobs)"
    for job_id in ("test", "build-web", "test-web", "bench"):
        job = jobs[job_id]
        assert job["permissions"]["pull-requests"] == "read"
        scope_steps = [s for s in job["steps"] if s.get("id") == "scope"]
        assert len(scope_steps) == 1
        if job.get("defaults", {}).get("run", {}).get("working-directory") == "web":
            assert scope_steps[0].get("working-directory") == "."
