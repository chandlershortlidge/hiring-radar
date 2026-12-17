"""A release or robot check cut off for time is undone and ticketed like a failed one; a
deploy dropped from the queue because a newer one took its place is not (HIR-969).

GitHub reports both a job stopped at its time limit and a job dropped from a concurrency
queue as "cancelled". A test run on 17 Dec showed how to tell them apart: in both cases
`!cancelled()` is true for the jobs after it, but only the job that ran keeps the outputs
of the steps it finished. So the deploy job sets `started` in its first step.

The workflow's `if:` conditions are evaluated here as written, by a small evaluator for
the part of GitHub's expression language they use.
"""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
JOBS = yaml.safe_load((WF / "site-watch.yml").read_text())["jobs"]


def evaluate(expr, needs, run_cancelled=False):
    """GitHub's `if:` for this workflow: ==, !=, &&, ||, !, (), always(), cancelled(),
    'strings' and needs.<job>.<result|outputs.x>. A missing value is ''."""
    expr = expr.replace("${{", "").replace("}}", "")

    def value(m):
        parts = m.group(0).split(".")[1:]
        v = needs
        for p in parts:
            v = v.get(p, {}) if isinstance(v, dict) else {}
        return repr(v if isinstance(v, str) else "")

    py = re.sub(r"needs(\.[\w-]+)+", value, expr)
    py = py.replace("always()", "True").replace("cancelled()", repr(run_cancelled))
    py = py.replace("&&", " and ").replace("||", " or ")
    py = re.sub(r"!(?!=)", " not ", py)
    return eval(py, {"__builtins__": {}}, {})


def scenario(deploy="success", started="true", robot="success", ok="true", login="", mode="deploy"):
    return {
        "plan": {"result": "success", "outputs": {"mode": mode}},
        "deploy": {"result": deploy, "outputs": {"started": started, "login": login}},
        "robot": {"result": robot, "outputs": {"ok": ok}},
    }


def rolls_back(needs, run_cancelled=False):
    return evaluate(JOBS["rollback"]["if"], needs, run_cancelled)


def records(needs, run_cancelled=False):
    return evaluate(JOBS["report"]["if"], needs, run_cancelled)


def files_ticket(needs):
    [step] = [s for s in JOBS["report"]["steps"] if s.get("name") == "File the ticket"]
    return evaluate(step["if"], needs)


DEPLOY_CUT_OFF = scenario(deploy="cancelled", started="true", robot="skipped", ok="")
DEPLOY_DROPPED_FROM_QUEUE = scenario(deploy="cancelled", started="", robot="skipped", ok="")
ROBOT_CUT_OFF = scenario(robot="cancelled", ok="")


def test_a_deploy_cut_off_for_time_is_rolled_back_recorded_and_ticketed():
    assert rolls_back(DEPLOY_CUT_OFF)
    assert records(DEPLOY_CUT_OFF)
    assert files_ticket(DEPLOY_CUT_OFF)


def test_a_robot_cut_off_for_time_is_rolled_back_recorded_and_ticketed():
    # 4 Dec, run 47264722217: the robot ran past its 30 minutes and all three were skipped.
    assert rolls_back(ROBOT_CUT_OFF)
    assert records(ROBOT_CUT_OFF)
    assert files_ticket(ROBOT_CUT_OFF)


def test_a_morning_robot_cut_off_is_ticketed_but_nothing_rolls_back():
    morning = scenario(deploy="skipped", started="", robot="cancelled", ok="", mode="morning")
    assert not rolls_back(morning)
    assert records(morning)
    assert files_ticket(morning)


def test_a_deploy_a_newer_one_replaced_in_the_queue_is_left_alone():
    # 16 Dec, run 49772975596: "Canceling since a higher priority waiting request for
    # deploy exists". Nothing of it reached the server; rolling back would undo the newer one.
    assert not rolls_back(DEPLOY_DROPPED_FROM_QUEUE)
    assert not records(DEPLOY_DROPPED_FROM_QUEUE)


@pytest.mark.parametrize("needs", [DEPLOY_CUT_OFF, ROBOT_CUT_OFF], ids=["deploy", "robot"])
def test_a_run_someone_cancelled_by_hand_is_left_alone(needs):
    assert not rolls_back(needs, run_cancelled=True)
    assert not records(needs, run_cancelled=True)


def test_a_cut_off_deploy_whose_login_was_refused_is_not_rolled_back():
    refused = scenario(deploy="cancelled", started="true", robot="skipped", ok="", login="refused")
    assert not rolls_back(refused)
    assert not records(refused)


def test_what_already_rolled_back_still_does_and_a_pass_still_does_not():
    assert rolls_back(scenario(ok="false"))
    assert rolls_back(scenario(deploy="failure", robot="skipped", ok=""))
    assert not rolls_back(scenario())
    assert records(scenario())
    assert not files_ticket(scenario())


def test_the_deploy_job_says_it_started_in_its_first_step():
    dep = yaml.safe_load((WF / "deploy.yml").read_text())
    job = dep["jobs"]["deploy"]
    assert job["steps"][0]["id"] == "started"
    assert 'echo "started=true" >> "$GITHUB_OUTPUT"' in job["steps"][0]["run"]
    assert job["outputs"]["started"] == "${{ steps.started.outputs.started }}"
    on = dep[True] if True in dep else dep["on"]  # YAML reads a bare `on:` as true
    assert (
        on["workflow_call"]["outputs"]["started"]["value"] == "${{ jobs.deploy.outputs.started }}"
    )


def test_the_ticket_says_a_cut_off_deploy_failed_and_a_cut_off_robot_ran_out_of_time():
    [step] = [s for s in JOBS["report"]["steps"] if s.get("name") == "File the ticket"]
    script = step["run"]
    picker = script[script.index('if [ "$MODE" = morning ]') : script.index('echo "Filing')]

    def pick(deploy, robot):
        return subprocess.run(
            ["bash", "-ec", picker + '\necho "$failed|$cutoff"'],
            capture_output=True,
            text=True,
            env={
                "PATH": "/usr/bin:/bin",
                "MODE": "deploy",
                "DEPLOY": deploy,
                "ROBOT": robot,
                "ROLLBACK": "success",
                "RECHECK": "true",
            },
            check=True,
        ).stdout.strip()

    assert pick("cancelled", "skipped") == "--deploy-failed|"
    assert pick("success", "cancelled") == "|--robot-cut-off"
    assert pick("success", "success") == "|"
    assert "$failed $cutoff" in script
