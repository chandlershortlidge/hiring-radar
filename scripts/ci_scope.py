"""Classify a pull request's changed files for CI fast-pathing (HIR-1291).

A pull request that only touches markdown documentation, `decisions/`, or `bug-memory/`
does not need to build the frontend, run vitest, run the Playwright test bench, or run
all 12,000+ Python tests. Instead, CI keeps every required check name green while running
only the targeted validation tests that actually read those markdown files (plus ruff and
guardrail_lint).

Conservative by design:
- Any event other than `pull_request` (`push`, `workflow_dispatch`, `merge_group`) always
  returns `docs_only=false` (full CI).
- Empty file lists, API errors, non-markdown files, code/config/workflow/taxonomy/eval
  files, or renames to/from a non-doc path all return `docs_only=false` (full CI).
- If any mapped validation test file is missing from disk, returns `docs_only=false`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent

# Exact root/folder markdown files allowed on the docs-only fast path, mapped to the
# pytest files that read or enforce invariants on them. Note: `evals/LABELING.md`
# and `.claude/**` are deliberately excluded so they always run full CI.
EXACT_DOC_TESTS: dict[str, tuple[str, ...]] = {
    "README.md": ("tests/test_product_name.py",),
    "DECISIONS.md": ("tests/test_decisions.py",),
    "AGENTS.md": (
        "tests/test_agent_rules.py",
        "tests/test_deploy_install_caddyfile.py",
        "tests/test_lead_pick.py",
        "tests/test_model_agnostic_process.py",
        "tests/test_pr_shots.py",
        "tests/test_product_name.py",
        "tests/test_removed_test_rule_text.py",
        "tests/test_rules_gate.py",
    ),
    "deploy/README.md": (
        "tests/test_deploy_install_caddyfile.py",
        "tests/test_deploy_install_units.py",
        "tests/test_legal_pages.py",
        "tests/test_repair.py",
    ),
    "taxonomy/README.md": ("tests/test_taxonomy.py",),
    "testbench/README.md": ("tests/test_product_name.py",),
    "scripts/README.md": ("tests/test_product_name.py",),
    "evals/README.md": ("tests/test_product_name.py",),
}

# Directory prefixes whose `.md` files are allowed on the docs-only fast path.
DIR_DOC_TESTS: dict[str, tuple[str, ...]] = {
    "decisions/": ("tests/test_decisions.py",),
    "bug-memory/": (
        "tests/test_bug_memory.py",
        "tests/test_bug_memory_match.py",
        "tests/test_bug_curator.py",
    ),
    "docs/": ("tests/test_product_name.py",),
    "process/": ("tests/test_feature_map.py", "tests/test_model_agnostic_process.py"),
}

# Specific files inside allowed directories that have an extra test reading them directly.
EXTRA_DOC_TESTS: dict[str, tuple[str, ...]] = {
    "docs/invariants.md": ("tests/test_invariants.py",),
    "decisions/2026-11-27-hir-473-deploy-applies-the-caddyfile.md": (
        "tests/test_deploy_install_caddyfile.py",
    ),
    "decisions/2026-12-04-hir-591-duplicates-retired-not-deleted.md": ("tests/test_repair.py",),
}

# GitHub REST API `pulls/{pr}/files` silently truncates at 3,000 entries.
PR_FILES_API_CAP = 3000


@dataclass(frozen=True)
class Scope:
    docs_only: bool
    pytest_targets: tuple[str, ...]
    reason: str


def _normalize(raw: str) -> str | None:
    p = raw.strip().replace("\\", "/")
    if not p or p.startswith("/"):
        return None
    parts = PurePosixPath(p).parts
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def tests_for_doc_path(raw: str) -> tuple[str, ...] | None:
    """Return the validation test files for a safe doc path, or None if not docs-only."""
    path = _normalize(raw)
    if path is None or not path.endswith(".md"):
        return None
    if path in EXACT_DOC_TESTS:
        return EXACT_DOC_TESTS[path]
    for prefix, base_tests in DIR_DOC_TESTS.items():
        if path.startswith(prefix):
            extra = EXTRA_DOC_TESTS.get(path, ())
            return tuple(sorted(set(base_tests) | set(extra)))
    return None


def classify(paths: Iterable[str], *, root: Path = ROOT) -> Scope:
    """Classify a PR's changed paths. Fails safe to full CI on empty or unknown paths."""
    cleaned = [p.strip() for p in paths if p and p.strip()]
    if not cleaned:
        return Scope(False, (), "no changed paths supplied; running full CI")

    targets: set[str] = set()
    for raw in cleaned:
        doc_tests = tests_for_doc_path(raw)
        if doc_tests is None:
            return Scope(False, (), f"non-doc path changed ({raw}); running full CI")
        targets.update(doc_tests)

    ordered = tuple(sorted(targets))
    missing = [t for t in ordered if not (root / t).is_file()]
    if missing:
        return Scope(
            False,
            (),
            f"mapped validation test missing ({', '.join(missing)}); running full CI",
        )
    return Scope(
        True,
        ordered,
        f"docs-only PR ({len(cleaned)} path(s)); running {len(ordered)} validation test file(s)",
    )


def fetch_pr_paths(repo: str, pr: str) -> list[str] | None:
    """Fetch changed and renamed-from paths for a PR via gh api.

    Returns None (fail safe to full CI) on any error, empty PR, REST 3,000-file cap,
    or count mismatch against `pulls/{pr}.changed_files`.
    """
    meta_proc = subprocess.run(
        ["gh", "api", f"repos/{repo}/pulls/{pr}", "--jq", ".changed_files"],
        capture_output=True,
        text=True,
        check=False,
    )
    if meta_proc.returncode != 0:
        print(
            f"ci_scope: gh api pulls/{pr} failed (rc={meta_proc.returncode}), falling back to "
            f"full CI: {meta_proc.stderr.strip()}",
            file=sys.stderr,
        )
        return None
    try:
        changed_files = int(meta_proc.stdout.strip())
    except ValueError:
        print(
            f"ci_scope: invalid changed_files={meta_proc.stdout.strip()!r}, falling back to full CI",
            file=sys.stderr,
        )
        return None
    if changed_files <= 0 or changed_files >= PR_FILES_API_CAP:
        print(
            f"ci_scope: changed_files={changed_files} (outside 1..{PR_FILES_API_CAP - 1}); "
            "falling back to full CI",
            file=sys.stderr,
        )
        return None

    cmd = [
        "gh",
        "api",
        f"repos/{repo}/pulls/{pr}/files",
        "--paginate",
        "--jq",
        ".[] | {filename, previous_filename} | @json",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        print(
            f"ci_scope: gh api failed (rc={proc.returncode}), falling back to full CI: "
            f"{proc.stderr.strip()}",
            file=sys.stderr,
        )
        return None

    entries = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if len(entries) != changed_files:
        print(
            f"ci_scope: file entry count mismatch ({len(entries)} != {changed_files}); "
            "falling back to full CI",
            file=sys.stderr,
        )
        return None

    paths: list[str] = []
    for raw in entries:
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            print("ci_scope: invalid JSON from gh api; falling back to full CI", file=sys.stderr)
            return None
        filename = (obj.get("filename") or "").strip()
        prev = (obj.get("previous_filename") or "").strip()
        if filename:
            paths.append(filename)
        if prev:
            paths.append(prev)
    return paths


def _write_github_output(output_path: Path, scope: Scope) -> None:
    with output_path.open("a", encoding="utf-8") as f:
        f.write(f"docs_only={'true' if scope.docs_only else 'false'}\n")
        f.write(f"pytest_targets={' '.join(scope.pytest_targets)}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Classify PR scope for CI fast-pathing.")
    parser.add_argument("--event", default="pull_request", help="GitHub event_name")
    parser.add_argument("--repo", default="", help="owner/repo")
    parser.add_argument("--pr", default="", help="Pull request number")
    parser.add_argument("--files-file", type=Path, default=None, help="Read paths from file")
    parser.add_argument("--github-output", type=Path, default=None, help="GITHUB_OUTPUT path")
    args = parser.parse_args(argv)

    if args.files_file is not None:
        paths = args.files_file.read_text(encoding="utf-8").splitlines()
        scope = classify(paths)
    elif args.event != "pull_request":
        scope = Scope(False, (), f"event is {args.event!r}; running full CI")
    elif not args.repo or not args.pr:
        scope = Scope(False, (), "missing --repo or --pr; running full CI")
    else:
        paths = fetch_pr_paths(args.repo, args.pr)
        if paths is None:
            scope = Scope(False, (), "failed to list PR files; running full CI")
        else:
            scope = classify(paths)

    print(f"ci_scope: docs_only={str(scope.docs_only).lower()} ({scope.reason})")
    if scope.pytest_targets:
        print(f"ci_scope: pytest_targets={' '.join(scope.pytest_targets)}")
    if args.github_output is not None:
        _write_github_output(args.github_output, scope)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
