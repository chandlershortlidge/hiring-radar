"""Unit tests for scripts/auto_review_check.py and .github/workflows/auto-review.yml (HIR-1305)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import auto_review_check as arc  # noqa: E402
import merge_reviewed as mr  # noqa: E402

REPO = "chandlershortlidge/hiring-radar"
REQUIRED = frozenset({"Python tests", "Frontend build"})


def _pr(
    *,
    state: str = "open",
    draft: bool = False,
    labels: list[str] | None = None,
    sha: str = "abc1234567890",
    ref: str = "chandlershortlidge/hir-1305-test",
    head_repo: str | None = REPO,
) -> dict:
    return {
        "number": 42,
        "state": state,
        "draft": draft,
        "labels": [{"name": name} for name in (labels or [])],
        "head": {
            "sha": sha,
            "ref": ref,
            "repo": {"full_name": head_repo} if head_repo is not None else None,
        },
    }


def _green_checks(*extra: tuple[str, str, str]) -> list[tuple[str, str, str]]:
    return [
        ("Python tests", "completed", "success"),
        ("Frontend build", "completed", "success"),
        ("Paperwork", "completed", "success"),
        ("Rules gate", "completed", "success"),
        *extra,
    ]


def test_eligible_when_ci_paperwork_rules_green_and_unreviewed():
    ok, reason = arc.eligible(
        _pr(),
        ["app/mcp_server.py"],
        _green_checks(),
        [],
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is True
    assert "abc1234" in reason


def test_ineligible_when_agents_paused():
    ok, reason = arc.eligible(
        _pr(),
        ["app/mcp_server.py"],
        _green_checks(),
        [],
        paused=True,
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is False
    assert "paused" in reason


@pytest.mark.parametrize(
    "label",
    [mr.PASSED, mr.STOP, mr.SENT_BACK, mr.UNDO],
)
def test_ineligible_when_pr_carries_terminal_or_blocking_label(label):
    ok, reason = arc.eligible(
        _pr(labels=[label]),
        ["app/mcp_server.py"],
        _green_checks(),
        [],
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is False
    assert label in reason


def test_ineligible_for_draft_closed_fork_and_bug_memory_draft():
    for pr_obj, files in (
        (_pr(draft=True), ["app/api.py"]),
        (_pr(state="closed"), ["app/api.py"]),
        (_pr(head_repo="stranger/hiring-radar"), ["app/api.py"]),
        (_pr(head_repo=None), ["app/api.py"]),
        (_pr(ref="bug-memory/hir-123"), ["bug-memory/drafts/hir-123.md"]),
    ):
        ok, _ = arc.eligible(
            pr_obj,
            files,
            _green_checks(),
            [],
            repo_full_name=REPO,
            required=REQUIRED,
        )
        assert ok is False


def test_ineligible_when_same_head_sha_already_reviewed():
    sha = "deadbeef12345"
    comments = [{"body": f"LGTM\n\n{arc.review_marker(sha)}"}]
    ok, reason = arc.eligible(
        _pr(sha=sha),
        ["app/api.py"],
        _green_checks(),
        comments,
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is False
    assert "already" in reason

    # A newer commit SHA is eligible again.
    ok2, _ = arc.eligible(
        _pr(sha="cafebabe98765"),
        ["app/api.py"],
        _green_checks(),
        comments,
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok2 is True


def test_ineligible_until_required_paperwork_rules_and_eval_gates_pass():
    # Missing Paperwork
    ok, reason = arc.eligible(
        _pr(),
        ["app/api.py"],
        [
            ("Python tests", "completed", "success"),
            ("Frontend build", "completed", "success"),
            ("Rules gate", "completed", "success"),
        ],
        [],
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is False and "Paperwork" in reason

    # Failed Rules gate
    ok, reason = arc.eligible(
        _pr(),
        ["app/api.py"],
        [
            ("Python tests", "completed", "success"),
            ("Frontend build", "completed", "success"),
            ("Paperwork", "completed", "success"),
            ("Rules gate", "completed", "failure"),
        ],
        [],
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is False and "Rules gate" in reason

    # Extractor change without green Eval gate
    ok, reason = arc.eligible(
        _pr(),
        ["app/extract.py"],
        _green_checks(),
        [],
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is False and "Eval gate" in reason

    # Extractor change with green Eval gate passes
    ok, _ = arc.eligible(
        _pr(),
        ["app/extract.py"],
        _green_checks(("Eval gate", "completed", "success")),
        [],
        repo_full_name=REPO,
        required=REQUIRED,
    )
    assert ok is True


def test_auto_review_workflow_is_valid_and_dispatches_merge_reviewed():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "auto-review.yml").read_text())
    on_block = wf.get("on") or wf.get(True)
    assert "workflow_run" not in on_block
    assert "workflow_dispatch" in on_block
    assert "check" in wf["jobs"] and "review" in wf["jobs"]
    review_job = wf["jobs"]["review"]
    assert review_job["concurrency"]["group"] == "auto-review-pr-${{ needs.check.outputs.pr }}"
    step_runs = "\n".join(s.get("run", "") for s in review_job["steps"])
    assert "bug-hunter" in step_runs
    assert "reviewer" in step_runs
    assert "gh workflow run merge-reviewed.yml" in step_runs


def test_gate_sparse_checkout_runs_auto_review_check_without_repo_root(tmp_path):
    """HIR-1307: `.gate` checked out from main must carry every package auto_review_check imports."""
    import os
    import shutil
    import subprocess

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "auto-review.yml").read_text())
    gate_steps = [
        s for s in wf["jobs"]["review"]["steps"] if (s.get("with") or {}).get("path") == ".gate"
    ]
    assert len(gate_steps) == 1
    sparse = [
        line.strip()
        for line in (gate_steps[0]["with"].get("sparse-checkout") or "").splitlines()
        if line.strip()
    ]
    assert {"scripts", "config", "app"} <= set(sparse)

    gate = tmp_path / ".gate"
    gate.mkdir()
    for rel in sparse:
        src = ROOT / rel
        dst = gate / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    work = tmp_path / "empty_pr_dir"
    work.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run(
        [sys.executable, str(gate / "scripts" / "auto_review_check.py"), "--help"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "auto_review_check.py" in proc.stdout
