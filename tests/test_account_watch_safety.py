"""Workflow and action safety checks for the account robot (HIR-1187).

Proves:
- `.github/workflows/site-watch.yml` has top-level `concurrency` (`cancel-in-progress: false`)
  and job-level `concurrency` (`cancel-in-progress: false`) on both `robot` and `recheck`,
  using distinct group names from `ci.yml` (`release`) and `deploy.yml` (`deploy`) so two
  overlapping runs never clobber the shared robot account and never deadlock.
- `.github/actions/robot-visitor/action.yml` scrubs `WATCH_ROBOT_SECRET` from `watch-out/`
  with `if: always()` before `actions/upload-artifact@v4`.
- `web/e2e/account-watch.spec.js` sends `X-Robot-Secret` via `robotSignIn` (never
  `page.request.post`) and warns loudly instead of silently skipping when accounts are
  enabled without `WATCH_ROBOT_SECRET`.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SITE_WATCH = ROOT / ".github" / "workflows" / "site-watch.yml"
CI = ROOT / ".github" / "workflows" / "ci.yml"
DEPLOY = ROOT / ".github" / "workflows" / "deploy.yml"
ROBOT_ACTION = ROOT / ".github" / "actions" / "robot-visitor" / "action.yml"
ACCOUNT_SPEC = ROOT / "web" / "e2e" / "account-watch.spec.js"


def test_site_watch_has_concurrency_without_cancelling_in_progress():
    wf = yaml.safe_load(SITE_WATCH.read_text())
    top = wf.get("concurrency")
    assert isinstance(top, dict), "site-watch.yml must define top-level concurrency"
    assert top.get("group"), "site-watch.yml concurrency must name a group"
    assert top.get("cancel-in-progress") is False


def test_robot_and_recheck_share_a_distinct_concurrency_group_without_deadlock():
    sw = yaml.safe_load(SITE_WATCH.read_text())
    ci = yaml.safe_load(CI.read_text())
    dep = yaml.safe_load(DEPLOY.read_text())

    top_group = sw["concurrency"]["group"]
    release_group = ci["jobs"]["release"]["concurrency"]["group"]
    deploy_group = dep["jobs"]["deploy"]["concurrency"]["group"]

    robot_conc = sw["jobs"]["robot"].get("concurrency")
    recheck_conc = sw["jobs"]["recheck"].get("concurrency")
    assert isinstance(robot_conc, dict) and robot_conc.get("cancel-in-progress") is False
    assert isinstance(recheck_conc, dict) and recheck_conc.get("cancel-in-progress") is False
    assert robot_conc["group"] == recheck_conc["group"]
    # Distinct from enclosing workflows/jobs so calling site-watch.yml from ci.yml never deadlocks.
    assert robot_conc["group"] not in {top_group, release_group, deploy_group}


def test_robot_visitor_action_scrubs_artifacts_before_upload():
    action = yaml.safe_load(ROBOT_ACTION.read_text())
    steps = action["runs"]["steps"]
    scrub_idx = next(
        (i for i, s in enumerate(steps) if "--scrub" in (s.get("run") or "")),
        None,
    )
    upload_idx = next(
        (
            i
            for i, s in enumerate(steps)
            if (s.get("uses") or "").startswith("actions/upload-artifact")
        ),
        None,
    )
    assert scrub_idx is not None, "robot-visitor action must scrub watch-out before uploading"
    assert upload_idx is not None
    assert scrub_idx < upload_idx
    assert steps[scrub_idx].get("if") == "always()"
    assert "WATCH_ROBOT_SECRET" in (steps[scrub_idx].get("env") or {})


def test_account_watch_spec_avoids_playwright_header_echo_and_warns_when_secret_missing():
    code = "\n".join(
        line for line in ACCOUNT_SPEC.read_text().splitlines() if not line.lstrip().startswith("//")
    )
    assert "page.request.post" not in code
    assert "X-Robot-Secret" not in code
    assert "test.skip(!SECRET" not in code
    assert "robotSignIn" in code
    assert "warnMissingRobotSecret" in code
