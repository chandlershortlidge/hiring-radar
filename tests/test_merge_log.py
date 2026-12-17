"""merge_log: a tag per merge with the nine facts, a line on the Merge log (HIR-597), and a
same-day alert on "Risky merges" for a merge that touched rules, a migration or spend (HIR-608).

Pure functions for the facts; `run` is driven with fakes for git, GitHub and Linear, so
nothing here pushes a tag or posts a comment.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("merge_log", ROOT / "scripts" / "merge_log.py")
ml = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ml)

REPO = "o/r"
RUN = "https://github.com/o/r/actions/runs/1"
BACKUP = "gs://b/db/hiring-radar-2026-12-03T100000Z.db.gz"
CODE = ["app/ingest.py", "tests/test_ingest.py"]


def test_pr_number_and_ticket_parsed_from_a_merge_subject():
    pr, branch = ml.parse_merge_subject(
        "Merge pull request #367 from chandlershortlidge/chandlershortlidge/hir-483-agents-act"
    )
    assert pr == 367
    assert ml.ticket_from_branch(branch) == "HIR-483"


def test_a_plain_commit_is_not_a_merge_and_a_branch_without_a_ticket_has_none():
    assert ml.parse_merge_subject("HIR-1 step 2: tests pass") is None
    assert ml.ticket_from_branch("chandlershortlidge/fix-typo") is None


def test_tag_message_has_all_nine_facts_in_order():
    f = ml.facts(
        REPO, 12, "o/hir-7-x", "Faster charts", "2026-12-03T10:00:00+00:00", CODE, "up", BACKUP, RUN
    )
    msg = ml.tag_message(f)
    keys = [line.split(":")[0] for line in msg.splitlines()]
    assert keys[: len(ml.FACT_KEYS)] == list(ml.FACT_KEYS)
    assert "merged: 2026-12-03T10:00:00+00:00" in msg
    assert "change: Faster charts" in msg
    assert "ticket: HIR-7" in msg
    assert "pr: #12 https://github.com/o/r/pull/12" in msg
    assert "rules: no" in msg and "migration: no" in msg and "spend: no" in msg
    assert "site: up" in msg
    assert f"backup: {BACKUP}" in msg
    assert "undo: gh workflow run undo-merge.yml -f pr=12" in msg
    assert "undoes" not in msg
    # The tag reads back into the same facts (the undo job does this).
    assert ml.parse_tag_message(msg)["undo"] == "gh workflow run undo-merge.yml -f pr=12"


def test_migration_and_rule_change_flags_come_from_the_file_list():
    files = CODE + ["app/migrations/014_add_column.sql", ".github/workflows/ci.yml"]
    f = ml.facts(REPO, 12, "b", "t", "d", files, "rolled-back", BACKUP, RUN)
    assert f["migration"] == "yes (app/migrations/014_add_column.sql)"
    assert f["rules"] == "yes (.github/workflows/ci.yml)"
    assert f["site"] == "rolled-back"
    # A .sql outside the migrations folder and a non-sql file in it are not migrations.
    assert ml.migration_files(["docs/x.sql", "app/migrations/README.md"]) == []


def test_undoes_is_set_for_an_undo_title():
    f = ml.facts(REPO, 20, "undo/pr-12", "Undo #12: Faster charts", "d", CODE, "up", BACKUP, RUN)
    assert f["undoes"] == "#12"
    assert "undoes: #12" in ml.tag_message(f)
    assert "(undoes #12)" in ml.comment_body(f)


def test_comment_has_the_facts_and_the_run_link():
    f = ml.facts(REPO, 12, "o/hir-7-x", "Faster charts", "d", CODE, "up", BACKUP, RUN)
    body = ml.comment_body(f)
    assert body.startswith("**#12 — Faster charts**")
    for k in ("merged", "ticket", "pr", "rules", "migration", "site", "backup", "undo"):
        assert f"- {k}: " in body
    assert f"[Run]({RUN})" in body


# --- run, with fakes ------------------------------------------------------------------------

M1 = ("a" * 40, "Merge pull request #10 from o/hir-1-first", "2026-12-01T10:00:00+00:00")
M2 = ("b" * 40, "Merge pull request #11 from o/hir-2-second", "2026-12-02T10:00:00+00:00")
M3 = ("c" * 40, "Merge pull request #12 from o/hir-3-third", "2026-12-03T10:00:00+00:00")


class FakeGit:
    def __init__(self, merges, tagged=()):
        self.merges = merges  # newest first
        self.tagged = set(tagged)
        self.pushed = []

    def merges_first_parent(self, sha, limit=200):
        return self.merges

    def tags(self):
        return set(self.tagged)

    def tag_and_push(self, name, sha, message):
        self.tagged.add(name)
        self.pushed.append((name, sha, message))


class FakeGitHub:
    def __init__(self, files=CODE):
        self._files = files

    def pull(self, n):
        return {"title": f"Title of {n}", "number": n}

    def files(self, n):
        return self._files


class FakeLinear:
    def __init__(self, fail=False, fail_alert=False):
        self.bodies = []
        self.alerts = []
        self.fail = fail
        self.fail_alert = fail_alert

    def log(self, body):
        if self.fail:
            raise RuntimeError("Linear: down")
        self.bodies.append(body)

    def alert(self, body):
        if self.fail_alert:
            raise RuntimeError("Linear: alert down")
        self.alerts.append(body)


def _run(git, github=None, linear=None, outcome="up"):
    linear = linear or FakeLinear()
    done = ml.run(
        REPO,
        "c" * 40,
        outcome,
        BACKUP,
        RUN,
        git,
        github or FakeGitHub(),
        linear,
        log=lambda s: None,
    )
    return done, linear


def test_every_merge_since_the_last_tag_is_tagged_oldest_first_and_logged():
    git = FakeGit([M3, M2, M1], tagged={"merge/pr-10"})
    done, linear = _run(git)
    assert done == ["merge/pr-11", "merge/pr-12"]
    assert [p[1] for p in git.pushed] == ["b" * 40, "c" * 40]
    assert "change: Title of 11" in git.pushed[0][2]
    assert [b.split("\n")[0] for b in linear.bodies] == [
        "**#11 — Title of 11**",
        "**#12 — Title of 12**",
    ]


def test_a_release_with_no_new_merge_tags_nothing():
    git = FakeGit([M3, M2, M1], tagged={"merge/pr-12", "merge/pr-11", "merge/pr-10"})
    done, linear = _run(git)
    assert done == [] and git.pushed == [] and linear.bodies == []


def test_an_already_tagged_merge_is_skipped_so_running_twice_changes_nothing():
    git = FakeGit([M3, M2, M1], tagged={"merge/pr-10"})
    _run(git)
    done, linear = _run(git)
    assert done == [] and len(git.pushed) == 2 and linear.bodies == []


def test_before_any_tag_exists_only_the_newest_merge_is_logged():
    # No back-fill of months of history on the first run.
    git = FakeGit([M3, M2, M1])
    done, _ = _run(git)
    assert done == ["merge/pr-12"]


def test_a_rollback_is_logged_against_the_merge_it_rolled_back():
    git = FakeGit([M3, M2], tagged={"merge/pr-11"})
    done, linear = _run(git, outcome="rolled-back")
    assert done == ["merge/pr-12"]
    assert "site: rolled-back" in git.pushed[0][2]
    assert "- site: rolled-back" in linear.bodies[0]


def test_linear_failure_raises_after_the_tag_is_pushed():
    git = FakeGit([M3, M2], tagged={"merge/pr-11"})
    with pytest.raises(RuntimeError, match="Linear"):
        _run(git, linear=FakeLinear(fail=True))
    assert [p[0] for p in git.pushed] == ["merge/pr-12"]


def test_a_merge_commit_that_is_not_a_pull_request_is_passed_over():
    other = ("d" * 40, "Merge branch 'hotfix'", "2026-12-03T11:00:00+00:00")
    git = FakeGit([other, M3, M2], tagged={"merge/pr-11"})
    done, _ = _run(git)
    assert done == ["merge/pr-12"]


def test_main_refuses_without_a_linear_key(monkeypatch, capsys):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    rc = ml.main(["--repo", REPO, "--sha", "c" * 40, "--outcome", "up", "--run-url", RUN])
    assert rc == 2
    assert "LINEAR_API_KEY" in capsys.readouterr().err


# --- HIR-608: the spend fact and the same-day alert -----------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "app/extract.py",
        "app/pipeline.py",
        "taxonomy/skills.json",
        "config/feeds.json",
        "evals/LABELER_PROMPT.md",
        "evals/thresholds.json",
    ],
)
def test_each_spend_path_sets_the_spend_flag(path):
    f = ml.facts(REPO, 12, "b", "t", "d", CODE + [path], "up", BACKUP, RUN)
    assert f["spend"] == f"yes ({path})"
    assert "spend: yes" in ml.tag_message(f)
    assert f"- spend: yes ({path})" in ml.comment_body(f)


def test_a_plain_change_is_not_spend():
    assert (
        ml.spend_files(
            CODE + ["app/extract_helpers.py", "evals/results/x/table.md", "evals/goldens/a.json"]
        )
        == []
    )
    assert ml.facts(REPO, 12, "b", "t", "d", CODE, "up", BACKUP, RUN)["spend"] == "no"


def test_spend_is_the_last_fact_and_reads_back_from_the_tag():
    f = ml.facts(REPO, 12, "b", "t", "d", CODE + ["app/extract.py"], "up", BACKUP, RUN)
    lines = ml.tag_message(f).splitlines()
    assert lines[len(ml.FACT_KEYS) - 1] == "spend: yes (app/extract.py)"
    assert ml.parse_tag_message(ml.tag_message(f))["spend"] == "yes (app/extract.py)"


@pytest.mark.parametrize(
    "path, flag",
    [
        (".github/workflows/ci.yml", "rules"),
        ("app/migrations/014_add_column.sql", "migration"),
        ("taxonomy/skills.json", "spend"),
    ],
)
def test_the_alert_fires_for_each_of_the_three_flags(path, flag):
    git = FakeGit([M3, M2], tagged={"merge/pr-11"})
    done, linear = _run(git, github=FakeGitHub(CODE + [path]))
    assert done == ["merge/pr-12"]
    assert len(linear.bodies) == 1  # the merge log still gets its line
    assert len(linear.alerts) == 1
    body = linear.alerts[0]
    assert ml.RISK_SENTENCES[flag] in body
    assert f"- {flag}: yes ({path})" in body
    assert "To undo it: `gh workflow run undo-merge.yml -f pr=12`" in body
    # Only the flags that are set are explained.
    for other in set(ml.RISK_SENTENCES) - {flag}:
        assert ml.RISK_SENTENCES[other] not in body


def test_a_plain_merge_does_not_alert():
    git = FakeGit([M3, M2], tagged={"merge/pr-11"})
    done, linear = _run(git)
    assert done == ["merge/pr-12"]
    assert linear.bodies and linear.alerts == []
    assert ml.alert_body(ml.facts(REPO, 12, "b", "t", "d", CODE, "up", BACKUP, RUN)) == ""


def test_a_failed_alert_raises_after_the_tag_is_pushed():
    git = FakeGit([M3, M2], tagged={"merge/pr-11"})
    with pytest.raises(RuntimeError, match="alert down"):
        _run(git, github=FakeGitHub(CODE + ["app/extract.py"]), linear=FakeLinear(fail_alert=True))
    assert [p[0] for p in git.pushed] == ["merge/pr-12"]


def test_the_alert_ticket_is_created_once_for_chandler_urgent_and_attended():
    """Linear.alert: first call finds nothing and creates the ticket assigned to Chandler at
    priority 1 with the `attended` label; the second finds it and only comments."""
    calls = []
    issues = []

    def post(payload):
        q = payload["query"]
        v = payload["variables"]
        calls.append((q.split("{")[0].strip(), v))
        if "issues(first: 1" in q:
            return {"data": {"issues": {"nodes": list(issues)}}}
        if "issueLabels" in q:
            return {"data": {"issueLabels": {"nodes": [{"id": "lbl-attended"}]}}}
        if "issueCreate" in q:
            issues.append({"id": "iss-1", "identifier": "HIR-999"})
            return {"data": {"issueCreate": {"issue": {"id": "iss-1", "identifier": "HIR-999"}}}}
        if "commentCreate" in q:
            return {"data": {"commentCreate": {"success": True}}}
        raise AssertionError(q)

    linear = ml.Linear("key", post=post)
    linear.alert("first")
    linear.alert("second")
    created = [v for q, v in calls if "input" in v]
    assert len(created) == 1
    fields = created[0]["input"]
    assert fields["title"] == ml.ALERT_TITLE
    assert fields["assigneeId"] == ml.CHANDLER_ID
    assert fields["priority"] == 1
    assert fields["labelIds"] == ["lbl-attended"]
    assert [v["body"] for q, v in calls if "body" in v] == ["first", "second"]


# --- removed tests (HIR-630) ---------------------------------------------------------------

PLAIN = [
    {"filename": "app/ingest.py", "status": "modified", "patch": "@@ -1 +1 @@\n-a = 1\n+a = 2"},
    {
        "filename": "tests/test_ingest.py",
        "status": "modified",
        "patch": "@@ -1,2 +1,4 @@\n def test_old():\n     pass\n+def test_new():\n+    pass",
    },
]
DROPPED = {
    "filename": "tests/test_pill.py",
    "status": "modified",
    "patch": "@@ -1,4 +1,1 @@\n-def test_shows_one_third_match():\n-    assert x\n keep = 1",
}
# The markers are split so this file's own diff does not read as switching a test off
# (the same trick as tests/test_rules_gate.py).
MARK = "@pytest.mark."
SKIPPED = {
    "filename": "tests/test_geo.py",
    "status": "modified",
    "patch": "@@ -1 +1,2 @@\n+" + MARK + "skip(reason='flaky')\n def test_geo():",
}
XFAILED = {
    "filename": "tests/test_geo.py",
    "status": "modified",
    "patch": "@@ -1 +1,2 @@\n+" + MARK + "xfail(strict=True, reason='HIR-1')\n def test_geo():",
}


@pytest.mark.parametrize(
    "change, expected",
    [
        (DROPPED, "test removed: test_shows_one_third_match (tests/test_pill.py)"),
        (SKIPPED, "a test is switched off (skip/xfail) in tests/test_geo.py"),
        (XFAILED, "a test is switched off (skip/xfail) in tests/test_geo.py"),
        (
            {"filename": "tests/test_gone.py", "status": "removed"},
            "test file deleted: tests/test_gone.py",
        ),
    ],
)
def test_a_removed_or_switched_off_test_sets_the_tests_fact(change, expected):
    f = ml.facts(REPO, 12, "b", "t", "d", PLAIN + [change], "up", BACKUP, RUN)
    assert f["tests"].startswith("yes (") and expected in f["tests"]
    assert "tests: yes" in ml.tag_message(f)
    assert "- tests: yes" in ml.comment_body(f)


def test_a_plain_diff_has_no_tests_fact_and_the_other_facts_still_read_file_names():
    f = ml.facts(REPO, 12, "b", "t", "d", PLAIN, "up", BACKUP, RUN)
    assert f["tests"] == "no"
    assert ml.alert_body(f) == ""
    # Dicts and bare names give the same rule, migration and spend facts.
    g = ml.facts(
        REPO,
        12,
        "b",
        "t",
        "d",
        PLAIN + [{"filename": "AGENTS.md", "status": "modified", "patch": ""}],
        "up",
        BACKUP,
        RUN,
    )
    assert g["rules"] == "yes (AGENTS.md)"
    # A moved test is not a removal.
    moved = [
        {"filename": "tests/test_a.py", "status": "modified", "patch": "-def test_x():"},
        {"filename": "tests/test_b.py", "status": "modified", "patch": "+def test_x():"},
    ]
    assert ml.facts(REPO, 12, "b", "t", "d", moved, "up", BACKUP, RUN)["tests"] == "no"
    # The nine facts and spend keep their place; tests comes after them.
    keys = [line.split(":")[0] for line in ml.tag_message(f).splitlines()]
    assert keys[: len(ml.FACT_KEYS) + 1] == list(ml.FACT_KEYS) + ["tests"]


def test_a_merge_that_removed_a_test_lands_on_risky_merges_with_the_test_name():
    git = FakeGit([M3, M2], tagged={"merge/pr-11"})
    done, linear = _run(git, github=FakeGitHub(PLAIN + [DROPPED]))
    assert done == ["merge/pr-12"]
    assert len(linear.bodies) == 1 and len(linear.alerts) == 1
    body = linear.alerts[0]
    assert ml.RISK_SENTENCES["tests"] in body
    assert "test_shows_one_third_match" in body
    for other in ("rules", "migration", "spend"):
        assert ml.RISK_SENTENCES[other] not in body


def test_github_files_are_read_with_their_patches(monkeypatch):
    seen = []

    def fake_run(*cmd):
        seen.append(cmd)
        return '{"filename": "tests/test_a.py", "status": "removed", "previous_filename": null, "patch": null}\n'

    monkeypatch.setattr(ml, "_run", fake_run)
    files = ml.GitHub("o/r").files(5)
    assert files == [
        {
            "filename": "tests/test_a.py",
            "status": "removed",
            "previous_filename": None,
            "patch": None,
        }
    ]
    assert "patch" in seen[0][-1]
    assert ml.tests_fact(files) == "yes (test file deleted: tests/test_a.py)"


# --- HIR-970: a rollback that failed is not logged as "rolled-back" ------------------------


def test_a_failed_rollback_is_logged_as_such():
    git = FakeGit([M3, M2], tagged={"merge/pr-11"})
    done, linear = _run(git, outcome="rollback-failed")
    assert done == ["merge/pr-12"]
    assert "site: rollback-failed" in git.pushed[0][2]
    assert "- site: rollback-failed" in linear.bodies[0]


def test_main_accepts_a_failed_rollback_as_an_outcome(monkeypatch, capsys):
    # It gets past the argument check to the key check, where it stops without a key.
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    argv = ["--repo", REPO, "--sha", "c" * 40, "--outcome", "rollback-failed", "--run-url", RUN]
    assert ml.main(argv) == 2
    assert "LINEAR_API_KEY" in capsys.readouterr().err


def test_the_workflow_logs_a_failed_rollback_as_rollback_failed():
    """The outcome lines in site-watch.yml, run as they are."""
    import subprocess

    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "site-watch.yml").read_text())
    [step] = [
        s
        for s in wf["jobs"]["report"]["steps"]
        if s.get("name") == "Log the merges this release covered"
    ]
    assert step["env"]["ROLLBACK"] == "${{ needs.rollback.result }}"
    script = step["run"]
    picker = script[script.index('if [ "$OK" = true ]') : script.index("git config")]

    def outcome(ok, rollback):
        return subprocess.run(
            ["bash", "-ec", picker + '\necho "$outcome"'],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", "OK": ok, "ROLLBACK": rollback},
            check=True,
        ).stdout.strip()

    assert outcome("true", "skipped") == "up"
    assert outcome("false", "success") == "rolled-back"
    assert outcome("", "success") == "rolled-back"  # a failed deploy, rolled back
    assert outcome("false", "failure") == "rollback-failed"
    assert outcome("", "failure") == "rollback-failed"
