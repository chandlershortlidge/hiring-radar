"""merge_log: a tag per merge with the eight facts, and a line on the Merge log (HIR-597).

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
        "Merge pull request #367 from chandlershortlidge/chandlershortlidge/hir-483-agents-act")
    assert pr == 367
    assert ml.ticket_from_branch(branch) == "HIR-483"


def test_a_plain_commit_is_not_a_merge_and_a_branch_without_a_ticket_has_none():
    assert ml.parse_merge_subject("HIR-1 step 2: tests pass") is None
    assert ml.ticket_from_branch("chandlershortlidge/fix-typo") is None


def test_tag_message_has_all_eight_facts_in_order():
    f = ml.facts(REPO, 12, "o/hir-7-x", "Faster charts", "2026-12-03T10:00:00+00:00", CODE, "up", BACKUP, RUN)
    msg = ml.tag_message(f)
    keys = [line.split(":")[0] for line in msg.splitlines()]
    assert keys[: len(ml.FACT_KEYS)] == list(ml.FACT_KEYS)
    assert "merged: 2026-12-03T10:00:00+00:00" in msg
    assert "change: Faster charts" in msg
    assert "ticket: HIR-7" in msg
    assert "pr: #12 https://github.com/o/r/pull/12" in msg
    assert "rules: no" in msg and "migration: no" in msg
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
    def __init__(self, fail=False):
        self.bodies = []
        self.fail = fail

    def log(self, body):
        if self.fail:
            raise RuntimeError("Linear: down")
        self.bodies.append(body)


def _run(git, github=None, linear=None, outcome="up"):
    linear = linear or FakeLinear()
    done = ml.run(REPO, "c" * 40, outcome, BACKUP, RUN, git, github or FakeGitHub(), linear, log=lambda s: None)
    return done, linear


def test_every_merge_since_the_last_tag_is_tagged_oldest_first_and_logged():
    git = FakeGit([M3, M2, M1], tagged={"merge/pr-10"})
    done, linear = _run(git)
    assert done == ["merge/pr-11", "merge/pr-12"]
    assert [p[1] for p in git.pushed] == ["b" * 40, "c" * 40]
    assert "change: Title of 11" in git.pushed[0][2]
    assert [b.split("\n")[0] for b in linear.bodies] == ["**#11 — Title of 11**", "**#12 — Title of 12**"]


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
