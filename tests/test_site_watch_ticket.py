"""Tests for scripts/site_watch_ticket.py (HIR-258). Linear is never called: a fake poster
stands in for the HTTP request and records what would have been sent."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "site_watch_ticket", ROOT / "scripts" / "site_watch_ticket.py"
)
swt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(swt)


def result(
    status="failed",
    msg="\x1b[2mexpect\x1b[22m(locator).toBeVisible() failed",
    shot="/r/x-desktop/test-failed-1.png",
):
    return {
        "status": status,
        "error": {"message": msg},
        "errors": [{"message": msg}],
        "attachments": [
            {"name": "screenshot", "contentType": "image/png", "path": shot},
            {
                "name": "error-context",
                "contentType": "text/markdown",
                "path": "/r/x/error-context.md",
            },
        ],
    }


def spec(title, *tests):
    return {
        "title": title,
        "tests": [
            {"projectName": p, "status": s, "results": [result(shot=f"/r/{p}/shot.png")]}
            for p, s in tests
        ],
    }


def report(*specs):
    # Playwright nests describe blocks as suites inside the file's suite.
    return {
        "suites": [
            {
                "title": "site-watch.spec.js",
                "specs": list(specs[:1]),
                "suites": [{"title": "inner", "specs": list(specs[1:])}],
            }
        ]
    }


def test_one_failure_per_path_with_both_widths_merged():
    r = report(
        spec("the add-a-job drawer opens", ("desktop", "unexpected"), ("phone", "unexpected")),
        spec("compare mode", ("desktop", "expected"), ("phone", "skipped")),
    )
    f = swt.failures(r)
    assert [x["test"] for x in f] == ["the add-a-job drawer opens"]
    assert f[0]["projects"] == ["desktop", "phone"]
    assert f[0]["screenshots"] == ["/r/desktop/shot.png", "/r/phone/shot.png"]


def test_colour_codes_are_stripped_from_the_error():
    f = swt.failures(report(spec("p", ("desktop", "unexpected"))))
    assert f[0]["error"] == "expect(locator).toBeVisible() failed"


def test_a_path_that_passed_on_retry_is_not_a_failure():
    assert swt.failures(report(spec("p", ("desktop", "flaky")))) == []


def test_a_skipped_retry_does_not_hide_the_first_attempts_error():
    # HIR-482: the robot runs its paths in order, so when an earlier path fails its retry,
    # this path's retry is skipped. The error and screenshot are on the attempt that ran.
    t = {
        "projectName": "phone",
        "status": "unexpected",
        "results": [
            result(msg="element(s) not found", shot="/r/phone/shot.png"),
            {"status": "skipped", "errors": [], "attachments": []},
        ],
    }
    f = swt.failures(
        report({"title": "the home page's compare link opens a comparison", "tests": [t]})
    )
    assert f[0]["error"] == "element(s) not found"
    assert f[0]["screenshots"] == ["/r/phone/shot.png"]


def test_failures_found_in_nested_suites():
    r = report(spec("top", ("desktop", "expected")), spec("nested", ("phone", "unexpected")))
    assert [x["test"] for x in swt.failures(r)] == ["nested"]


def test_screenshot_url_is_relative_to_the_results_folder(tmp_path):
    shot = tmp_path / "results" / "a-desktop" / "test-failed-1.png"
    assert (
        swt.shot_url(str(shot), str(tmp_path / "results"), "https://raw.example/site-watch/9/")
        == "https://raw.example/site-watch/9/a-desktop/test-failed-1.png"
    )
    # A file outside the published folder has no public URL: no broken image in the ticket.
    assert (
        swt.shot_url("/elsewhere/x.png", str(tmp_path / "results"), "https://raw.example") is None
    )


class FakeLinear:
    """Answers the three queries the script makes; `open` is the title of an already-open issue."""

    def __init__(self, open_title=None, fixed=()):
        # `fixed`: identifiers of tickets with the asked title closed as done in the window.
        self.open_title, self.fixed, self.sent = open_title, list(fixed), []

    def __call__(self, payload):
        self.sent.append(payload)
        q, v = payload["query"], payload["variables"]
        if "issues(" in q and "completedAt" in q:
            return {
                "data": {
                    "issues": {
                        "nodes": [
                            {"identifier": i, "completedAt": f"2026-11-{n:02d}T10:00:00Z"}
                            for n, i in enumerate(self.fixed, 1)
                        ]
                    }
                }
            }
        if "issues(" in q:
            nodes = (
                [{"id": "uuid-1", "identifier": "HIR-900"}] if v["title"] == self.open_title else []
            )
            return {"data": {"issues": {"nodes": nodes}}}
        if "issueLabels" in q:
            return {"data": {"issueLabels": {"nodes": [{"id": f"label-{v['name']}"}]}}}
        if "issueCreate" in q:
            return {"data": {"issueCreate": {"issue": {"identifier": "HIR-901"}}}}
        if "commentCreate" in q:
            return {"data": {"commentCreate": {"success": True}}}
        raise AssertionError(q)

    def created(self):
        return [p["variables"]["input"] for p in self.sent if "issueCreate" in p["query"]]


def write_report(tmp_path, r):
    p = tmp_path / "report.json"
    p.write_text(json.dumps(r))
    return str(p)


def run(argv, fake):
    return swt.main(argv, linear=swt.Linear("k", post=fake))


def test_deploy_failure_files_an_autopilot_ticket_saying_it_was_rolled_back(tmp_path):
    fake = FakeLinear()
    rep = write_report(
        tmp_path, report(spec("the add-a-job drawer opens", ("phone", "unexpected")))
    )
    assert (
        run(
            [
                "--kind",
                "deploy",
                "--report",
                rep,
                "--change",
                "abc1234 Merge pull request #150",
                "--rolled-back-to",
                "def5678",
                "--run-url",
                "https://gh/run/1",
            ],
            fake,
        )
        == 0
    )
    [issue] = fake.created()
    assert issue["title"] == 'Site watch: "the add-a-job drawer opens" fails'
    assert issue["labelIds"] == ["label-autopilot"]
    assert "assigneeId" not in issue
    for needle in (
        "rolled back",
        "abc1234 Merge pull request #150",
        "def5678",
        "phone",
        "https://gh/run/1",
    ):
        assert needle in issue["description"]


def test_a_broken_mcp_tool_is_named_as_a_tool_not_a_screen_width(tmp_path):
    """HIR-366: the MCP checks run as their own project, "mcp", which is not a width."""
    fake = FakeLinear()
    title = "MCP tool get_job: get the full details of one job from that search"
    rep = write_report(tmp_path, report(spec(title, ("mcp", "unexpected"))))
    assert (
        run(
            [
                "--kind",
                "deploy",
                "--report",
                rep,
                "--change",
                "abc1234 Merge pull request #150",
                "--rolled-back-to",
                "def5678",
            ],
            fake,
        )
        == 0
    )
    [issue] = fake.created()
    assert issue["title"] == f'Site watch: "{title}" fails'
    assert issue["labelIds"] == ["label-autopilot"]
    body = issue["description"]
    assert f"**Failing MCP tool:** {title}." in body and "what the tool answered" in body
    assert "width" not in body and "The deploy was rolled back" in body


def test_a_break_already_ticketed_gets_a_comment_not_a_second_ticket(tmp_path):
    fake = FakeLinear(open_title='Site watch: "compare mode" fails')
    rep = write_report(tmp_path, report(spec("compare mode", ("desktop", "unexpected"))))
    assert run(["--kind", "morning", "--report", rep], fake) == 0
    assert fake.created() == []
    [comment] = [p["variables"] for p in fake.sent if "commentCreate" in p["query"]]
    assert comment["issue"] == "uuid-1"
    assert "morning run" in comment["body"]


def test_two_broken_paths_are_two_tickets(tmp_path):
    fake = FakeLinear()
    rep = write_report(
        tmp_path, report(spec("a", ("desktop", "unexpected")), spec("b", ("phone", "unexpected")))
    )
    run(["--kind", "morning", "--report", rep], fake)
    assert [i["title"] for i in fake.created()] == [
        'Site watch: "a" fails',
        'Site watch: "b" fails',
    ]


def test_rollback_failed_goes_to_chandler_and_not_to_an_agent(tmp_path):
    fake = FakeLinear()
    rep = write_report(tmp_path, report(spec("home loads", ("desktop", "unexpected"))))
    run(
        [
            "--kind",
            "rollback-failed",
            "--report",
            rep,
            "--change",
            "abc",
            "--rolled-back-to",
            "def",
        ],
        fake,
    )
    [issue] = fake.created()
    assert issue["title"] == "Site down and rollback failed"
    assert issue["assigneeId"] == swt.CHANDLER_ID
    assert issue["priority"] == 1
    assert "labelIds" not in issue
    assert "home loads" in issue["description"]


def test_uptime_ticket(tmp_path):
    fake = FakeLinear()
    run(["--kind", "uptime", "--detail", "HTTP 502 from /api/stats"], fake)
    [issue] = fake.created()
    assert issue["title"] == "Site watch: the site does not answer"
    assert "HTTP 502" in issue["description"]
    assert issue["labelIds"] == ["label-autopilot"]


def test_an_outage_already_ticketed_adds_nothing():
    # Uptime is checked every five minutes; a comment each time would bury the ticket.
    fake = FakeLinear(open_title="Site watch: the site does not answer")
    run(["--kind", "uptime", "--detail", "HTTP 502"], fake)
    assert fake.created() == []
    assert not [p for p in fake.sent if "commentCreate" in p["query"]]


def test_a_red_run_with_no_failing_path_still_files_a_ticket(tmp_path):
    fake = FakeLinear()
    run(["--kind", "deploy", "--report", str(tmp_path / "missing.json")], fake)
    [issue] = fake.created()
    assert "robot visitor itself" in issue["title"]


def test_without_a_key_it_prints_the_ticket_and_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    assert swt.main(["--kind", "uptime"]) == 2
    out = capsys.readouterr()
    assert "would file: Site watch: the site does not answer" in out.out
    assert "LINEAR_API_KEY is not set" in out.err


def test_a_linear_error_is_raised_not_swallowed():
    import pytest

    lin = swt.Linear("k", post=lambda p: {"errors": [{"message": "bad"}]})
    with pytest.raises(RuntimeError, match="bad"):
        lin.open_issue("x")


# --- the same break after two fixes (HIR-260) ---------------------------------------------


def test_one_earlier_fix_still_goes_to_an_agent(tmp_path):
    fake = FakeLinear(fixed=["HIR-300"])
    rep = write_report(tmp_path, report(spec("compare mode", ("desktop", "unexpected"))))
    run(["--kind", "deploy", "--report", rep], fake)
    [issue] = fake.created()
    assert issue["labelIds"] == ["label-autopilot"]
    assert "broken again" not in issue["description"]


def test_the_third_break_after_two_fixes_is_not_handed_to_an_agent(tmp_path, capsys):
    fake = FakeLinear(fixed=["HIR-300", "HIR-310"])
    rep = write_report(tmp_path, report(spec("compare mode", ("desktop", "unexpected"))))
    assert run(["--kind", "deploy", "--report", rep], fake) == 0
    [issue] = fake.created()
    assert (
        issue["title"] == 'Site watch: "compare mode" fails'
    )  # same title: a 4th failure comments
    assert issue["labelIds"] == ["label-attended"]
    assert "assigneeId" not in issue  # Monday, not a ping
    assert issue["description"].startswith(
        "**This has broken again after 2 fixes in the last 30 days** (HIR-300, HIR-310)"
    )
    assert "rolled back" in issue["description"]  # the ordinary ticket text follows
    assert "Monday summary" in capsys.readouterr().out


def test_fixes_are_counted_per_title_among_done_tickets_of_the_last_30_days(tmp_path):
    fake = FakeLinear(fixed=["HIR-300", "HIR-310"])
    rep = write_report(tmp_path, report(spec("compare mode", ("desktop", "unexpected"))))
    run(["--kind", "morning", "--report", rep], fake)
    [q] = [p for p in fake.sent if "completedAt" in p["query"]]
    assert q["variables"]["title"] == 'Site watch: "compare mode" fails'
    assert 'type: {eq: "completed"}' in q["query"] and '"-P30D"' in q["query"]


def test_an_outage_after_two_fixes_is_not_handed_to_an_agent():
    fake = FakeLinear(fixed=["HIR-300", "HIR-310"])
    run(["--kind", "uptime", "--detail", "HTTP 502"], fake)
    assert fake.created()[0]["labelIds"] == ["label-attended"]


def test_an_open_ticket_is_commented_on_without_counting_fixes(tmp_path):
    fake = FakeLinear(open_title='Site watch: "compare mode" fails', fixed=["HIR-300", "HIR-310"])
    rep = write_report(tmp_path, report(spec("compare mode", ("desktop", "unexpected"))))
    run(["--kind", "morning", "--report", rep], fake)
    assert fake.created() == [] and not [p for p in fake.sent if "completedAt" in p["query"]]


def test_rollback_failed_is_unchanged_by_earlier_fixes(tmp_path):
    fake = FakeLinear(fixed=["HIR-300", "HIR-310"])
    run(["--kind", "rollback-failed", "--report", str(tmp_path / "none.json")], fake)
    [issue] = fake.created()
    assert issue["assigneeId"] == swt.CHANDLER_ID and "labelIds" not in issue


def test_when_earlier_fixes_cannot_be_counted_the_ticket_is_still_filed_for_an_agent(
    tmp_path, capsys
):
    class NoCount(FakeLinear):
        def __call__(self, payload):
            if "completedAt" in payload["query"]:
                return {"errors": [{"message": "bad filter"}]}
            return super().__call__(payload)

    fake = NoCount()
    rep = write_report(tmp_path, report(spec("compare mode", ("desktop", "unexpected"))))
    assert run(["--kind", "deploy", "--report", rep], fake) == 0
    assert fake.created()[0]["labelIds"] == ["label-autopilot"]
    assert "could not count earlier fixes" in capsys.readouterr().err


# --- a rollback that never ran is not "site down and rollback failed" (HIR-317) -----------


def test_a_rollback_that_could_not_log_in_says_so_and_goes_to_chandler(tmp_path):
    fake = FakeLinear()
    rep = write_report(tmp_path, report(spec("a job card", ("phone", "unexpected"))))
    run(
        [
            "--kind",
            "rollback-not-done",
            "--rollback-problem",
            "login",
            "--report",
            rep,
            "--change",
            "8a8bffe Merge #185",
            "--rolled-back-to",
            "733607b",
        ],
        fake,
    )
    [issue] = fake.created()
    assert issue["title"] == "Deploy failed the robot visitor and the rollback did not run"
    body = issue["description"]
    assert "The rollback could not log in to the server." in body
    assert "The site is still on the new version:** 8a8bffe Merge #185" in body
    assert "The rollback would have put back:** 733607b" in body
    assert "a job card (phone)" in body and "not run a second time" in body
    # Not the wording of the ticket for a rollback that ran and did not help.
    assert "Site down" not in issue["title"] and "still fails" not in body
    # A version the robot failed is live and no agent can reach the server: Chandler's.
    assert issue["assigneeId"] == swt.CHANDLER_ID and issue["priority"] == 1
    assert "labelIds" not in issue


def test_a_rollback_that_failed_for_another_reason_does_not_claim_a_login_problem(tmp_path):
    fake = FakeLinear()
    run(["--kind", "rollback-not-done", "--report", str(tmp_path / "none.json")], fake)
    [issue] = fake.created()
    assert "The rollback job failed before it finished." in issue["description"]
    assert "could not log in" not in issue["description"]


def test_a_rollback_with_no_version_to_go_back_to_says_so_and_why(tmp_path):
    # HIR-1033: on 17 Dec the lookup of the last good version was refused by GitHub's rate
    # limit, and the ticket said only that the rollback "failed before it finished".
    fake = FakeLinear()
    run(
        [
            "--kind",
            "rollback-not-done",
            "--rollback-problem",
            "no-target",
            "--rollback-why",
            "the site-good tag could not be read after 4 tries: API rate limit exceeded",
            "--report",
            str(tmp_path / "none.json"),
        ],
        fake,
    )
    [issue] = fake.created()
    body = issue["description"]
    assert "could not find which version to go back to" in body
    assert "nothing there was changed" in body
    assert (
        "Why: the site-good tag could not be read after 4 tries: API rate limit exceeded." in body
    )
    assert "Whether the old version is back is not known" not in body


def test_the_workflow_files_the_right_ticket_for_each_way_a_rollback_ends():
    """The shell lines in site-watch.yml that pick the ticket, run as they are."""
    import subprocess

    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())
    [step] = [s for s in wf["jobs"]["report"]["steps"] if s.get("name") == "File the ticket"]
    assert step["env"]["ROLLBACK_LOGIN"] == "${{ needs.rollback.outputs.login }}"
    script = step["run"]
    picker = script[script.index('if [ "$MODE" = morning ]') : script.index('echo "Filing')]
    assert '--rollback-problem "$problem"' in script

    def pick(mode, rollback, recheck, login="", good="a" * 40):
        out = subprocess.run(
            ["bash", "-ec", picker + '\necho "$kind $problem"'],
            capture_output=True,
            text=True,
            env={
                "PATH": "/usr/bin:/bin",
                "MODE": mode,
                "ROLLBACK": rollback,
                "RECHECK": recheck,
                "ROLLBACK_LOGIN": login,
                "GOOD": good,
            },
            check=True,
        )
        return out.stdout.strip()

    # No version to go back to was found before the deploy (HIR-1033).
    assert pick("deploy", "failure", "", good="") == "rollback-not-done no-target"
    assert step["env"]["WHY"] == "${{ needs.plan.outputs.why }}"
    assert '--rollback-why "$WHY"' in script
    assert pick("morning", "skipped", "") == "morning other"
    assert pick("deploy", "success", "true") == "deploy other"
    assert pick("deploy", "success", "false") == "rollback-failed other"
    assert pick("deploy", "failure", "", "refused") == "rollback-not-done login"
    assert pick("deploy", "failure", "") == "rollback-not-done other"
    # deploy.yml hands the reason up: the step, the job and the workflow each pass it on.
    dep = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy.yml").read_text())
    assert (
        dep[True]["workflow_call"]["outputs"]["login"]["value"]
        == "${{ jobs.deploy.outputs.login }}"
    )
    assert dep["jobs"]["deploy"]["outputs"]["login"] == "${{ steps.vm.outputs.login }}"
    assert (
        'if [ "$rc" = 75 ]; then echo "login=refused" >> "$GITHUB_OUTPUT"; fi'
        in dep["jobs"]["deploy"]["steps"][-1]["run"]
    )


# --- "site down" only when nothing passed on the rolled-back site (HIR-359) ----------------


def two_reports(tmp_path, first, recheck):
    a, b = tmp_path / "first.json", tmp_path / "recheck.json"
    a.write_text(json.dumps(first))
    b.write_text(json.dumps(recheck))
    return [
        "--kind",
        "rollback-failed",
        "--report",
        str(a),
        "--recheck-report",
        str(b),
        "--change",
        "8d329b6 Merge pull request #217",
        "--rolled-back-to",
        "46b4276",
        "--run-url",
        "https://gh/run/7",
    ]


def test_a_path_that_still_fails_on_a_site_that_is_up_goes_to_an_agent_not_to_chandler(tmp_path):
    """19 Nov: the rolled-back site passed eight of nine paths and Chandler got "site down"."""
    fake = FakeLinear()
    first = report(
        spec("each filter reaches the server", ("desktop", "unexpected"), ("phone", "unexpected"))
    )
    recheck = report(
        spec("home loads", ("desktop", "expected"), ("phone", "flaky")),
        spec("a job card", ("desktop", "expected"), ("phone", "unexpected")),
    )
    assert run(two_reports(tmp_path, first, recheck), fake) == 0
    [issue] = fake.created()
    assert (
        issue["title"] == 'Site watch: "a job card" fails'
    )  # the second run's failure, not the first's
    assert issue["labelIds"] == ["label-autopilot"]
    assert "assigneeId" not in issue and issue["priority"] == 2
    body = issue["description"]
    for needle in (
        "**the site is up**",
        "probably not caused by the deploy",
        "a job card — at phone width",
        "8d329b6 Merge pull request #217",
        "put back by the rollback:** 46b4276",
        "- each filter reaches the server (desktop and phone)",
        "https://gh/run/7",
    ):
        assert needle in body
    # The Monday summary reads this sentence to say the change was rolled back (app/site_watch_week.py).
    assert "The deploy was rolled back" in body
    assert "![screenshot]" not in body  # the second run's screenshots are not published


def test_every_path_that_still_fails_gets_its_own_ticket(tmp_path):
    fake = FakeLinear()
    recheck = report(
        spec("home loads", ("desktop", "flaky"), ("phone", "unexpected")),
        spec("each filter", ("desktop", "unexpected"), ("phone", "skipped")),
    )
    run(
        two_reports(tmp_path, report(spec("each filter", ("desktop", "unexpected"))), recheck), fake
    )
    assert [i["title"] for i in fake.created()] == [
        'Site watch: "home loads" fails',
        'Site watch: "each filter" fails',
    ]


def test_site_down_when_no_path_passed_after_the_rollback_and_the_ticket_shows_both_runs(tmp_path):
    fake = FakeLinear()
    first = report(spec("compare mode", ("desktop", "unexpected")))
    recheck = report(
        spec("home loads", ("desktop", "unexpected"), ("phone", "unexpected")),
        spec("each filter", ("desktop", "skipped"), ("phone", "skipped")),
    )
    run(two_reports(tmp_path, first, recheck), fake)
    [issue] = fake.created()
    assert issue["title"] == "Site down and rollback failed"
    assert (
        issue["assigneeId"] == swt.CHANDLER_ID
        and issue["priority"] == 1
        and "labelIds" not in issue
    )
    after, before = issue["description"].split(
        "What it found on the new version, before the rollback:"
    )
    assert "No visitor path passed on the rolled-back site" in after
    assert "- home loads (desktop and phone)" in after and "compare mode" not in after
    assert "- compare mode (desktop)" in before and "home loads" not in before


def test_site_down_when_the_second_report_is_missing_unreadable_or_names_no_failure(tmp_path):
    """Any doubt about the rolled-back site stays on the urgent side."""
    first = report(spec("compare mode", ("desktop", "unexpected")))
    argv = two_reports(tmp_path, first, report(spec("home loads", ("desktop", "expected"))))
    for case in ("no failing path", "not json", "missing", "not passed at all"):
        recheck = tmp_path / "recheck.json"
        if case == "not json":
            recheck.write_text("<html>")
        elif case == "missing":
            recheck.unlink()
        elif case == "not passed at all":
            argv = [a for a in argv if a not in ("--recheck-report", str(recheck))]
        fake = FakeLinear()
        assert run(argv, fake) == 0, case
        [issue] = fake.created()
        assert issue["title"] == "Site down and rollback failed", case
        assert "could not be read or names no failing path" in issue["description"], case
        assert "- compare mode (desktop)" in issue["description"], case


def test_the_workflow_hands_the_second_report_to_the_ticket_script():
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())
    steps = wf["jobs"]["report"]["steps"]
    [get] = [s for s in steps if s.get("with", {}).get("name") == "watch-recheck"]
    # The robot's composite action uploads web/watch-out/ under this name from the recheck job.
    [robot] = [s for s in wf["jobs"]["recheck"]["steps"] if s.get("id") == "robot"]
    assert robot["with"]["artifact"] == "watch-recheck"
    assert get["continue-on-error"] is True  # a missing artifact must not stop the ticket
    [file] = [s for s in steps if s.get("name") == "File the ticket"]
    assert steps.index(get) < steps.index(file)
    assert f"--recheck-report {get['with']['path']}/report.json" in file["run"]


def test_a_failing_rolled_back_site_turns_its_job_red_and_still_posts_the_alert(tmp_path):
    """HIR-713, the 8 Dec run: after the rollback the robot failed the Skill demand check on
    the old version too, on desktop and phone, but its job showed green, so the run read
    "bad release, old version fine". Replays that run's workflow logic as written."""
    import subprocess

    import yaml

    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())["jobs"]
    recheck = jobs["recheck"]

    # 1. The job goes red when the robot found a failure there, and only then.
    [red] = [
        s for s in recheck["steps"] if s.get("name") == "Red when the rolled-back site fails too"
    ]
    assert recheck["steps"][-1] is red  # after the robot, so its report is uploaded first
    assert red["env"]["OK"] == "${{ steps.robot.outputs.ok }}"
    assert "continue-on-error" not in red and "continue-on-error" not in recheck

    def step_exit(ok):
        return subprocess.run(
            ["bash", "-ec", red["run"]],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", "OK": ok},
        )

    failed = step_exit("false")
    assert failed.returncode == 1
    assert "failed on the rolled-back site too" in failed.stdout
    assert step_exit("true").returncode == 0
    assert step_exit("").returncode == 1  # no answer from the robot is not a pass

    # 2. A red job here blocks nothing else and rolls back nothing twice: the ticket job
    # runs whatever this job's colour, and the rollback waits only for the first robot run.
    assert recheck["outputs"]["ok"] == "${{ steps.robot.outputs.ok }}"
    assert "recheck" in jobs["report"]["needs"]
    assert jobs["report"]["if"].startswith("always() && (needs.robot.result == 'success' ||")
    assert "recheck" not in jobs["rollback"]["needs"]
    assert "recheck" not in jobs["rollback"]["if"]

    # 3. The alert: the ticket job picks the rolled-back kind from this job's `ok`...
    [file] = [s for s in jobs["report"]["steps"] if s.get("name") == "File the ticket"]
    assert file["env"]["RECHECK"] == "${{ needs.recheck.outputs.ok }}"
    script = file["run"]
    picker = script[script.index('if [ "$MODE" = morning ]') : script.index('echo "Filing')]
    kind = subprocess.run(
        ["bash", "-ec", picker + '\necho "$kind"'],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "MODE": "deploy", "ROLLBACK": "success", "RECHECK": "false"},
        check=True,
    ).stdout.strip()
    assert kind == "rollback-failed"

    # ...and posts that the rolled-back version fails too: on 8 Dec the path's ticket was
    # already open, so it went in as a comment there.
    path = "each filter reaches the server and the page redraws"
    first = report(spec(path, ("desktop", "unexpected"), ("phone", "unexpected")))
    after = report(
        spec("home loads", ("desktop", "expected")),
        spec(path, ("desktop", "unexpected"), ("phone", "unexpected")),
    )
    for open_title in (None, f'Site watch: "{path}" fails'):
        fake = FakeLinear(open_title=open_title)
        assert run(two_reports(tmp_path, first, after), fake) == 0
        posted = [
            p["variables"].get("input", {}).get("description") or p["variables"].get("body")
            for p in fake.sent
            if "issueCreate" in p["query"] or "commentCreate" in p["query"]
        ]
        assert len(posted) == 1, open_title
        assert "failed on that version too" in posted[0]
        assert "**The deploy was rolled back**" in posted[0]


# --- each version is checked with its own paths (HIR-523) ----------------------------------


def test_each_robot_run_checks_out_the_version_it_is_checking():
    """30 Nov: after a rollback the robot looked for the new Connect Claude button, from
    main's checks, on the older version a rollback had put back, which never had one."""
    import yaml

    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())["jobs"]

    def checkout(job):
        # The other checkout is the waiting script from the workflow's own commit (HIR-524).
        [step] = [
            s
            for s in jobs[job]["steps"]
            if s.get("uses", "").startswith("actions/checkout")
            and s.get("with", {}).get("path") != ".quiet"
        ]
        return step.get("with", {}).get("ref")

    assert checkout("robot") == "${{ needs.plan.outputs.sha }}"  # the deployed or live commit
    assert checkout("recheck") == "${{ needs.plan.outputs.good }}"  # the rollback target
    assert "plan" in jobs["recheck"]["needs"]  # without it that output is empty
    assert jobs["rollback"]["with"]["sha"] == "${{ needs.plan.outputs.good }}"  # the same commit


def test_the_morning_run_checks_the_live_version_not_the_newest_commit(tmp_path):
    import shutil
    import subprocess

    import yaml

    [step] = [
        s
        for s in yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())[
            "jobs"
        ]["plan"]["steps"]
        if s.get("id") == "p"
    ]
    good, main, drill = "a" * 40, "b" * 40, "c" * 40
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    # The plan job's sparse checkout of the rollback-target script (HIR-969).
    (tmp_path / ".plan" / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "rollback_target.py", tmp_path / ".plan" / "scripts")

    def plan(event, call_mode="", call_sha="", drill_sha="", tag=True, api_limited=False):
        gh = (
            bin_ / "gh"
        )  # stands in for GitHub: answers with the site-good commit, or "no such tag"
        # The tag lookup by ref answers JSON; the morning run's lookup asks for .sha only.
        ref = f'{{"object": {{"type": "commit", "sha": "{good}"}}}}'
        gh.write_text(
            f"#!/bin/sh\ncase \"$2\" in */git/ref/*) echo '{ref}';; *) echo {good};; esac\n"
            if tag
            else "#!/bin/sh\necho 'gh: Not Found (HTTP 404)' >&2\nexit 1\n"
        )
        if api_limited:  # HIR-1033: the API refuses every call, as on 17 Dec
            gh.write_text("#!/bin/sh\necho 'gh: API rate limit exceeded (HTTP 403)' >&2\nexit 1\n")
        gh.chmod(0o755)
        # git ls-remote reads the tag without the API (HIR-1033): the tag's line, or nothing.
        git = bin_ / "git"
        git.write_text(
            f"#!/bin/sh\nprintf '{good}\\trefs/tags/site-good\\n'\n" if tag else "#!/bin/sh\n"
        )
        git.chmod(0o755)
        out = tmp_path / "out"
        out.write_text("")
        subprocess.run(
            ["bash", "-ec", step["run"]],
            check=True,
            capture_output=True,
            text=True,
            cwd=tmp_path,
            env={
                "PATH": f"{bin_}:/usr/bin:/bin",
                "EVENT": event,
                "CALL_MODE": call_mode,
                "CALL_SHA": call_sha,
                "DRILL_SHA": drill_sha,
                "GITHUB_SHA": main,
                "GITHUB_OUTPUT": str(out),
                "REPO": "o/r",
                "GH_TOKEN": "t",
                "RUNNER_TEMP": str(tmp_path),
            },
        )
        return dict(line.split("=", 1) for line in out.read_text().splitlines())

    assert plan("schedule") == {"mode": "morning", "sha": good, "good": good}
    assert plan("workflow_dispatch") == {"mode": "morning", "sha": good, "good": good}
    # before the tag exists; no rollback target either (morning runs never roll back)
    no_tag = plan("schedule", tag=False)
    assert {k: no_tag[k] for k in ("mode", "sha", "good")} == {
        "mode": "morning",
        "sha": main,
        "good": "",
    }
    assert "commit before this one could not be read" in no_tag["why"]  # said, for the ticket
    # HIR-1033: the API refusing every call no longer leaves a deploy without a target.
    assert plan("push", call_mode="deploy", call_sha=main, api_limited=True) == {
        "mode": "deploy",
        "sha": main,
        "good": good,
    }
    assert plan("push", call_mode="deploy", call_sha=main) == {
        "mode": "deploy",
        "sha": main,
        "good": good,
    }
    assert plan("workflow_dispatch", drill_sha=drill) == {
        "mode": "deploy",
        "sha": drill,
        "good": good,
    }


# --- a deploy that fails is rolled back and recorded too (HIR-760) -------------------------


def test_a_deploy_that_never_came_up_is_rolled_back_checked_and_recorded():
    """10 Dec: the new version's server did not answer within the deploy's wait, the
    deploy job went red, and the robot visitor and the rollback were both skipped, so an
    unchecked version stayed live. The workflow's conditions, read as written."""
    import yaml

    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())["jobs"]

    # The rollback target is known before the deploy, not only after a robot run.
    assert jobs["plan"]["outputs"]["good"] == "${{ steps.p.outputs.good }}"
    assert "good" not in jobs["robot"]["outputs"]

    # The rollback runs when the deploy failed, unless the server refused the login.
    rb = jobs["rollback"]
    assert {"plan", "deploy", "robot"} <= set(rb["needs"])
    assert rb["if"].startswith("always() && ")  # or a failed deploy skips it, as on 10 Dec
    assert "needs.robot.outputs.ok == 'false'" in rb["if"]
    assert "needs.deploy.result == 'failure'" in rb["if"]
    assert "needs.deploy.outputs.login != 'refused'" in rb["if"]
    # The robot still waits for a deploy that succeeded: it never checks a half-deployed site.
    assert "needs.deploy.result == 'success'" in jobs["robot"]["if"]

    # The rolled-back site is checked, and the result is recorded.
    assert jobs["recheck"]["if"] == "always() && needs.rollback.result == 'success'"
    rep = jobs["report"]
    assert "needs.deploy.result == 'failure'" in rep["if"]
    assert "needs.deploy.outputs.login != 'refused'" in rep["if"]
    steps = {s.get("name"): s for s in rep["steps"]}
    file = steps["File the ticket"]
    assert "needs.deploy.result == 'failure'" in file["if"]
    assert file["env"]["DEPLOY"] == "${{ needs.deploy.result }}"
    assert "$failed" in file["run"]
    # The rolled-back site's report is fetched after a failed deploy too.
    [get] = [s for s in rep["steps"] if s.get("with", {}).get("name") == "watch-recheck"]
    assert "needs.deploy.result == 'failure'" in get["if"]
    # The site-good tag only moves on a robot pass, never after a failed deploy.
    assert steps["Passed — remember this commit as the rollback target"]["if"] == (
        "needs.robot.outputs.ok == 'true'"
    )


def test_the_workflow_passes_deploy_failed_only_when_the_deploy_failed():
    import subprocess

    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())
    [step] = [s for s in wf["jobs"]["report"]["steps"] if s.get("name") == "File the ticket"]
    script = step["run"]
    picker = script[script.index('if [ "$MODE" = morning ]') : script.index('echo "Filing')]

    def pick(deploy, rollback, recheck):
        return subprocess.run(
            ["bash", "-ec", picker + '\necho "$kind|$failed"'],
            capture_output=True,
            text=True,
            env={
                "PATH": "/usr/bin:/bin",
                "MODE": "deploy",
                "DEPLOY": deploy,
                "ROLLBACK": rollback,
                "RECHECK": recheck,
            },
            check=True,
        ).stdout.strip()

    assert pick("failure", "success", "true") == "deploy|--deploy-failed"
    assert pick("failure", "success", "false") == "rollback-failed|--deploy-failed"
    assert pick("failure", "failure", "") == "rollback-not-done|--deploy-failed"
    assert pick("success", "success", "true") == "deploy|"


def deploy_failed_args(kind, *extra):
    return [
        "--kind",
        kind,
        "--deploy-failed",
        "--report",
        "/nonexistent/report.json",
        "--change",
        "79a4cdb Merge pull request #547",
        "--rolled-back-to",
        "b5370ce",
        "--run-url",
        "https://gh/run/9",
        *extra,
    ]


def test_a_failed_deploy_that_was_rolled_back_goes_to_an_agent(tmp_path):
    fake = FakeLinear()
    assert run(deploy_failed_args("deploy"), fake) == 0
    [issue] = fake.created()
    assert issue["title"] == "Site watch: a deploy failed and was rolled back"
    assert issue["labelIds"] == ["label-autopilot"]
    assert "assigneeId" not in issue
    d = issue["description"]
    for needle in ("**it was rolled back**", "79a4cdb", "b5370ce", "https://gh/run/9"):
        assert needle in d
    assert "the robot visitor itself" not in d  # not "the robot crashed"


def test_a_failed_deploy_whose_rollback_fails_too_goes_to_chandler(tmp_path):
    fake = FakeLinear()
    assert run(deploy_failed_args("rollback-failed"), fake) == 0
    [issue] = fake.created()
    assert issue["title"] == "Site down and rollback failed"
    assert issue["assigneeId"] == swt.CHANDLER_ID
    d = issue["description"]
    # HIR-970: it says the deploy failed, and lists nothing "found" on a version never checked.
    assert "**Deploy that failed:** 79a4cdb" in d
    assert "never checked it" in d
    assert "What it found on the new version" not in d


def test_a_failed_deploy_whose_rollback_did_not_run_says_the_deploy_failed(tmp_path):
    fake = FakeLinear()
    assert run(deploy_failed_args("rollback-not-done"), fake) == 0
    [issue] = fake.created()
    d = issue["description"]
    assert issue["assigneeId"] == swt.CHANDLER_ID
    assert d.startswith("A deploy failed and the automatic rollback did not run.")
    assert "failed the robot visitor" not in d
    assert "never checked the new version" in d


# --- a robot visitor cut off for time is a failure, with its own ticket (HIR-969) ---------


def test_a_robot_cut_off_for_time_gets_a_ticket_that_says_so(tmp_path):
    fake = FakeLinear()
    args = [
        "--kind",
        "deploy",
        "--robot-cut-off",
        "--report",
        "/nonexistent/report.json",
        "--change",
        "79a4cdb Merge pull request #547",
        "--rolled-back-to",
        "b5370ce",
    ]
    assert run(args, fake) == 0
    [issue] = fake.created()
    assert issue["title"] == 'Site watch: "the robot visitor ran out of time" fails'
    assert issue["labelIds"] == ["label-autopilot"]
    d = issue["description"]
    assert "time limit" in d and "b5370ce" in d
    assert "the robot visitor itself" not in d  # not "no failing path in the report"


def test_a_robot_cut_off_keeps_the_paths_it_had_already_found_failing(tmp_path):
    rep = tmp_path / "report.json"
    rep.write_text(json.dumps(report(spec("compare mode", ("desktop", "unexpected")))))
    fake = FakeLinear()
    assert run(["--kind", "morning", "--robot-cut-off", "--report", str(rep)], fake) == 0
    titles = [i["title"] for i in fake.created()]
    assert titles == [
        'Site watch: "compare mode" fails',
        'Site watch: "the robot visitor ran out of time" fails',
    ]


def test_a_robot_cut_off_during_setup_says_setup_and_does_not_blame_the_site():
    """HIR-1091: when setup ran out of time before the robot step started (4 Dec), the
    ticket must say setup ran out of time and must not blame the site."""
    from app import site_watch_week as sw

    for kind in ("deploy", "morning", "rollback-not-done", "rollback-failed"):
        fake = FakeLinear()
        args = [
            "--kind",
            kind,
            "--robot-cut-off",
            "--robot-started",
            "no",
            "--report",
            "/nonexistent/report.json",
            "--change",
            "79a4cdb Merge pull request #547",
            "--rolled-back-to",
            "b5370ce",
        ]
        assert run(args, fake) == 0
        [issue] = fake.created()
        d = issue["description"]
        assert "setup" in d and "never reached the site" in d
        assert "the site answered too slowly or not at all" not in d
        assert "the last page it was waiting for" not in d
        assert sw.is_robot_ticket(issue["title"])
        if kind in ("deploy", "morning"):
            assert (
                issue["title"]
                == 'Site watch: "the robot visitor ran out of time during setup" fails'
            )


def test_a_robot_cut_off_after_starting_still_mentions_the_site():
    fake = FakeLinear()
    args = [
        "--kind",
        "deploy",
        "--robot-cut-off",
        "--robot-started",
        "yes",
        "--report",
        "/nonexistent/report.json",
        "--change",
        "79a4cdb Merge pull request #547",
        "--rolled-back-to",
        "b5370ce",
    ]
    assert run(args, fake) == 0
    [issue] = fake.created()
    assert issue["title"] == 'Site watch: "the robot visitor ran out of time" fails'
    d = issue["description"]
    assert "the site answered too slowly or not at all" in d
    assert "the last page it was waiting for" in d


def test_cut_off_tickets_say_only_one_thing_about_which_version_is_live():
    """HIR-1091: rollback-not-done and morning tickets with --robot-cut-off must not
    contradict themselves by saying 'the site was rolled back'."""
    for started in ("yes", "no"):
        for kind, must_have in (
            ("rollback-not-done", "The site is still on the new version"),
            ("morning", "Nothing was rolled back"),
        ):
            fake = FakeLinear()
            args = [
                "--kind",
                kind,
                "--robot-cut-off",
                "--robot-started",
                started,
                "--report",
                "/nonexistent/report.json",
                "--change",
                "79a4cdb Merge pull request #547",
                "--rolled-back-to",
                "b5370ce",
            ]
            assert run(args, fake) == 0
            [issue] = fake.created()
            d = issue["description"]
            assert must_have in d
            assert "the site was rolled back" not in d


# --- what is reported after a failed release (HIR-970) -------------------------------------


def test_a_failed_deploy_whose_rolled_back_site_fails_some_paths_still_gets_its_own_ticket(
    tmp_path,
):
    """The rolled-back site is up but one path fails there. Before HIR-970 the only tickets
    said the robot failed right after the deploy, though it never ran on it."""
    after = report(
        spec("home loads", ("desktop", "expected")),
        spec("compare mode", ("desktop", "unexpected")),
    )
    b = tmp_path / "recheck.json"
    b.write_text(json.dumps(after))
    fake = FakeLinear()
    assert run(deploy_failed_args("rollback-failed", "--recheck-report", str(b)), fake) == 0
    deploy, path = fake.created()
    assert deploy["title"] == "Site watch: a deploy failed and was rolled back"
    assert deploy["labelIds"] == ["label-autopilot"]
    assert "compare mode" in deploy["description"]
    assert "passed every path" not in deploy["description"]
    assert path["title"] == 'Site watch: "compare mode" fails'
    d = path["description"]
    assert d.startswith("A deploy failed before the robot visitor could check it.")
    assert "failed right after a deploy" not in d
    assert "the deploy itself (no robot run)" not in d
    assert "never checked it" in d
    # Still counted as rolled back by the Monday summary.
    from app import site_watch_week as sw

    assert sw.ROLLED_BACK in d


def test_a_failed_deploy_never_says_the_robot_ran_on_the_new_version(tmp_path):
    """Every ticket a failed deploy can file, whatever the rollback did."""
    after = report(
        spec("home loads", ("desktop", "expected")),
        spec("compare mode", ("desktop", "unexpected")),
    )
    b = tmp_path / "recheck.json"
    b.write_text(json.dumps(after))
    cases = [
        deploy_failed_args("deploy"),
        deploy_failed_args("rollback-failed"),
        deploy_failed_args("rollback-failed", "--recheck-report", str(b)),
        deploy_failed_args("rollback-not-done"),
        deploy_failed_args("rollback-not-done", "--deploy-reached-server", "no"),
        deploy_failed_args("rollback-not-done", "--deploy-reached-server", "yes"),
    ]
    for argv in cases:
        fake = FakeLinear()
        assert run(argv, fake) == 0
        for issue in fake.created():
            text = issue["title"] + "\n" + issue["description"]
            for claim in (
                "failed the robot visitor",
                "failed right after a deploy",
                "What it found on the new version",
                "What the robot visitor found on the new version",
            ):
                assert claim not in text, (argv, claim)


def test_a_failed_deploy_whose_rollback_did_not_run_is_titled_for_what_happened(tmp_path):
    fake = FakeLinear()
    assert run(deploy_failed_args("rollback-not-done"), fake) == 0
    [issue] = fake.created()
    assert issue["title"] == "Deploy failed and the rollback did not run"
    # The robot did run and fail: the old title stays, so an open ticket is still found.
    fake = FakeLinear()
    assert run(["--kind", "rollback-not-done", "--report", "/nonexistent.json"], fake) == 0
    [issue] = fake.created()
    assert issue["title"] == "Deploy failed the robot visitor and the rollback did not run"


def test_a_deploy_that_never_reached_the_server_says_nothing_there_changed(tmp_path):
    fake = FakeLinear()
    assert (
        run(
            deploy_failed_args(
                "rollback-not-done",
                "--deploy-reached-server",
                "no",
                "--rollback-reached-server",
                "no",
            ),
            fake,
        )
        == 0
    )
    d = fake.created()[0]["description"]
    assert "Nothing on the server was changed" in d
    assert "half on it" not in d
    # Unknown or reached: the cautious wording stays.
    for extra in ((), ("--deploy-reached-server", "yes")):
        fake = FakeLinear()
        assert run(deploy_failed_args("rollback-not-done", *extra), fake) == 0
        assert "half on it" in fake.created()[0]["description"]


def test_nothing_changed_is_said_only_when_the_rollback_did_not_reach_the_server_either():
    """HIR-1094: the rollback is a deploy too; one that reached the server and then failed
    may have changed it, even though the first deploy never got there."""
    no = ("--deploy-reached-server", "no")
    for extra, nothing in (
        (("--rollback-reached-server", "no"), True),
        # Refused at login: it never ran anything there, though it had said it was about to.
        (("--rollback-reached-server", "yes", "--rollback-problem", "login"), True),
        (("--rollback-reached-server", "yes"), False),
        ((), False),  # not known
    ):
        fake = FakeLinear()
        assert run(deploy_failed_args("rollback-not-done", *no, *extra), fake) == 0
        d = fake.created()[0]["description"]
        assert ("Nothing on the server was changed" in d) is nothing, extra
        if not nothing:
            assert "the rollback may have changed the server" in d, extra
            assert "still on the version that was live before" not in d, extra


def test_the_workflow_says_whether_the_failed_deploy_reached_the_server():
    import subprocess

    import yaml

    dep = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy.yml").read_text())
    assert (
        dep[True]["workflow_call"]["outputs"]["reached_server"]["value"]
        == "${{ jobs.deploy.outputs.reached_server }}"
    )
    assert dep["jobs"]["deploy"]["outputs"]["reached_server"] == (
        "${{ steps.vm.outputs.reached_server }}"
    )
    vm = dep["jobs"]["deploy"]["steps"][-1]["run"]
    # Set before the server is contacted, never after.
    assert vm.index('echo "reached_server=true"') < vm.index("vm-ssh.sh")

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())
    [step] = [s for s in wf["jobs"]["report"]["steps"] if s.get("name") == "File the ticket"]
    assert step["env"]["REACHED"] == "${{ needs.deploy.outputs.reached_server }}"
    assert step["env"]["ROLLBACK_REACHED"] == "${{ needs.rollback.outputs.reached_server }}"
    script = step["run"]
    assert "$failed $cutoff $reached $rb_reached" in script
    picker = script[script.index('if [ "$MODE" = morning ]') : script.index('echo "Filing')]

    def pick(deploy, reached, rollback_reached="", var="reached"):
        return subprocess.run(
            ["bash", "-ec", picker + f'\necho "${var}"'],
            capture_output=True,
            text=True,
            env={
                "PATH": "/usr/bin:/bin",
                "MODE": "deploy",
                "DEPLOY": deploy,
                "ROLLBACK": "failure",
                "REACHED": reached,
                "ROLLBACK_REACHED": rollback_reached,
            },
            check=True,
        ).stdout.strip()

    assert pick("failure", "true") == "--deploy-reached-server yes"
    assert pick("failure", "") == "--deploy-reached-server no"
    assert pick("cancelled", "") == "--deploy-reached-server no"
    assert pick("success", "true") == ""
    rb = lambda deploy, r: pick(deploy, "", r, var="rb_reached")  # noqa: E731
    assert rb("failure", "true") == "--rollback-reached-server yes"
    assert rb("failure", "") == "--rollback-reached-server no"
    assert rb("success", "true") == ""


def test_the_ticket_is_filed_even_when_the_merge_log_or_the_screenshots_fail():
    """Before HIR-970 a failed merge-log step skipped every step after it, the ticket too."""
    import yaml

    steps = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())["jobs"][
        "report"
    ]["steps"]
    names = [s.get("name") for s in steps]
    log = names.index("Log the merges this release covered")
    for s in steps[log + 1 :]:
        # Every step after the merge log runs after a failure above it.
        assert s["if"].startswith("!cancelled() && "), s.get("name") or s["with"]
    publish = steps[names.index("Publish the screenshots")]
    assert publish["continue-on-error"] is True
    [first] = [s for s in steps if s.get("with", {}).get("name") == "watch-first"]
    assert first["continue-on-error"] is True


def test_a_broken_sign_in_check_is_named_as_sign_in_not_a_screen_width(tmp_path):
    """HIR-565: the account robot runs as its own project, "account", which is not a width."""
    fake = FakeLinear()
    title = "sign in, save a job, edit the profile, sign out"
    rep = write_report(tmp_path, report(spec(title, ("account", "unexpected"))))
    args = [
        "--kind",
        "deploy",
        "--report",
        rep,
        "--change",
        "abc1234",
        "--rolled-back-to",
        "def5678",
    ]
    assert run(args, fake) == 0
    [issue] = fake.created()
    assert issue["title"] == f'Site watch: "{title}" fails'
    body = issue["description"]
    assert f"**Failing sign-in check:** {title}." in body
    assert "width" not in body and "The deploy was rolled back" in body


def test_deploy_config_changed_rollback_alerts_chandler_directly(tmp_path):
    """HIR-1305: a deploy/* auto-merge that breaks post-deploy checks and rolls back
    still assigns an Urgent ticket directly to Chandler."""
    fake = FakeLinear()
    rep = write_report(tmp_path, report(spec("MCP tool match_profile", ("mcp", "unexpected"))))
    args = [
        "--kind",
        "deploy",
        "--report",
        rep,
        "--change",
        "abc1234 Merge pull request #1200",
        "--rolled-back-to",
        "def5678",
        "--deploy-config-changed",
    ]
    assert run(args, fake) == 0
    [issue] = fake.created()
    assert issue["assigneeId"] == swt.CHANDLER_ID
    assert issue["priority"] == 1
    assert "labelIds" not in issue
    assert "deploy/*" in issue["description"]
    assert "rolled back" in issue["description"].lower()
