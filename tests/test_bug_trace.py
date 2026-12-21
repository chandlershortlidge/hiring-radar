"""Tracing a fixed bug back to its change and the reviews that passed it (HIR-1039).

Each test builds a small real git history with GitHub-style merge commits, so the blame and
the merge mapping run exactly as on main. No model is called anywhere in the trace.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import bug_trace as bt  # noqa: E402

ENV = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


class Repo:
    def __init__(self, path):
        self.path = path
        self.pr = 0
        self.git("init", "-q", "-b", "main")
        self.write("app/core.py", "a = 1\nb = 2\nc = 3\n")
        self.commit("start")

    def git(self, *args):
        return subprocess.run(
            ["git", *ENV, *args], cwd=self.path, check=True, text=True, capture_output=True
        ).stdout

    def write(self, rel, text):
        p = self.path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)

    def merge_pr(self, title, changes, commit_msg=None, n=None):
        """One pull request: a branch with one commit of `changes`, merged with --no-ff."""
        self.pr = n or self.pr + 1
        branch = f"o/hir-{self.pr}-x"
        self.git("switch", "-q", "-c", branch)
        for rel, text in changes.items():
            self.write(rel, text)
        self.commit(commit_msg or title)
        self.git("switch", "-q", "main")
        self.git(
            "merge",
            "-q",
            "--no-ff",
            branch,
            "-m",
            f"Merge pull request #{self.pr} from {branch}",
            "-m",
            title,
        )
        return self.pr

    def tracer(self):
        return bt.Git(cwd=self.path, main="main")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_names_the_pull_request_that_wrote_the_fixed_line(repo):
    bad = repo.merge_pr("HIR-1: add d", {"app/core.py": "a = 1\nb = 2\nc = 3\nd = a / b\n"})
    repo.merge_pr("HIR-2: other file", {"app/other.py": "x = 1\n"})
    fix = repo.merge_pr("HIR-3: fix d", {"app/core.py": "a = 1\nb = 2\nc = 3\nd = a / max(b, 1)\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] == bad
    assert r["candidates"][0]["lines"] == 1
    assert r["bug_files"] == ["app/core.py"]


def test_several_writers_are_all_listed_and_most_lines_wins(repo):
    one = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 10\nb = 20\nc = 3\n"})
    two = repo.merge_pr("HIR-2: y", {"app/core.py": "a = 10\nb = 20\nc = 30\n"})
    fix = repo.merge_pr("HIR-3: fix", {"app/core.py": "a = 0\nb = 0\nc = 0\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] == one
    assert [c["pr"] for c in r["candidates"]] == [one, two]


def test_a_fix_that_only_adds_lines_says_not_found(repo):
    repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 2\nc = 3\nd = 4\n"})
    fix = repo.merge_pr(
        "HIR-2: add a guard", {"app/core.py": "a = 1\nb = 2\nc = 3\nd = 4\nguard = True\n"}
    )
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] is None
    assert r["note"].startswith("not found")


@pytest.mark.parametrize(
    "title", ["Undo #4: add d", "Revert the cache", "HIR-814: revert the background refill (#600)"]
)
def test_a_revert_is_skipped_with_a_reason(repo, title):
    repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 9\nc = 3\n"})
    fix = repo.merge_pr(title, {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] is None
    assert r["skip"].startswith("skipped: the fix is a revert")


def test_a_fix_that_only_touches_tests_is_skipped_with_a_reason(repo):
    repo.merge_pr("HIR-1: x", {"tests/test_core.py": "assert 1\n"})
    fix = repo.merge_pr("HIR-2: fix the test", {"tests/test_core.py": "assert 2\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["skip"].startswith("skipped: the fix only touches tests")


def test_test_files_in_a_mixed_fix_are_not_blamed(repo):
    bad = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 9\nc = 3\n"})
    repo.merge_pr("HIR-2: tests", {"tests/test_core.py": "assert b == 9\n"})
    fix = repo.merge_pr(
        "HIR-3: fix",
        {"app/core.py": "a = 1\nb = 2\nc = 3\n", "tests/test_core.py": "assert b == 2\n"},
    )
    r = bt.introducing(repo.tracer(), fix)
    assert [c["pr"] for c in r["candidates"]] == [bad]


def test_a_reformatting_change_is_looked_past(repo):
    bad = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb  =  9\nc = 3\n"})
    repo.merge_pr(
        "HIR-2: tidy", {"app/core.py": "a = 1\nb = 9\nc = 3\n"}, commit_msg="ruff format the app"
    )
    fix = repo.merge_pr("HIR-3: fix", {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] == bad


def test_an_unknown_fix_pull_request_says_so(repo):
    r = bt.introducing(repo.tracer(), 99)
    assert r["main"] is None and "not found" in r["note"]


# --- review runs -----------------------------------------------------------------------------


class Runs:
    def __init__(self, records):
        self.records = records

    def review_records(self, pr):
        return [r for r in self.records if r["pr"] == pr]


def rec(rid, pr, verdict, files=()):
    return {
        "id": rid,
        "pr": pr,
        "verdict": verdict,
        "findings": [{"file": f, "claim": "x"} for f in files],
    }


def test_review_runs_mark_who_did_not_flag_it():
    runs = Runs(
        [
            rec("pr5-r1-reviewer-sent_back-1", 5, "sent_back", ["app/core.py"]),
            rec("pr5-r2-reviewer-sent_back-2", 5, "sent_back", ["web/x.js"]),
            rec("pr5-r3-reviewer-pass-3", 5, "pass"),
            rec("pr6-r1-reviewer-pass-4", 6, "pass"),
        ]
    )
    out = bt.review_runs(runs, 5, ["app/core.py"])
    assert out == [
        ("pr5-r1-reviewer-sent_back-1", "sent_back", True),
        ("pr5-r2-reviewer-sent_back-2", "sent_back", False),
        ("pr5-r3-reviewer-pass-3", "pass", False),
    ]


def test_review_records_are_read_from_the_review_runs_branch(repo):
    repo.git("switch", "-q", "--orphan", "review-runs")
    repo.git("rm", "-rqf", "--ignore-unmatch", ".")
    record = rec("pr1-r1-reviewer-pass-120000", 1, "pass") | {"ended_at": "2026-12-18T12:00:00Z"}
    repo.write("runs/2026-12-18/pr1-r1-reviewer-pass-120000.json", json.dumps(record))
    repo.write("runs/2026-12-18/pr11-r1-reviewer-pass-120000.json", json.dumps(record | {"pr": 11}))
    repo.commit("records")
    repo.git("update-ref", bt.RUNS_REF, "review-runs")
    repo.git("switch", "-q", "main")
    got = repo.tracer().review_records(1)
    assert [r["id"] for r in got] == ["pr1-r1-reviewer-pass-120000"]


def test_the_reviewers_own_record_replaces_the_rebuilt_one(repo):
    """HIR-1044: one verdict with two records is listed once, as the reviewer recorded it."""
    repo.git("switch", "-q", "--orphan", "review-runs")
    repo.git("rm", "-rqf", "--ignore-unmatch", ".")
    rebuilt = rec("pr1-r1-reviewer-sent_back-120000", 1, "sent_back") | {
        "ended_at": "2026-12-18T12:00:00Z",
        "round": 1,
        "role": "reviewer",
        "source": "github",
    }
    own = rec("pr1-r1-reviewer-sent_back-115900", 1, "sent_back", ["app/core.py"]) | {
        "ended_at": "2026-12-18T11:59:00Z",
        "round": 1,
        "role": "reviewer",
        "source": "reviewer",
    }
    later = rec("pr1-r2-reviewer-pass-130000", 1, "pass") | {
        "ended_at": "2026-12-18T13:00:00Z",
        "round": 2,
        "role": "reviewer",
        "source": "github",
    }
    for r in (rebuilt, own, later):
        repo.write(f"runs/2026-12-18/{r['id']}.json", json.dumps(r))
    repo.commit("records")
    repo.git("update-ref", bt.RUNS_REF, "review-runs")
    repo.git("switch", "-q", "main")
    got = repo.tracer().review_records(1)
    assert [r["id"] for r in got] == [
        "pr1-r1-reviewer-sent_back-115900",
        "pr1-r2-reviewer-pass-130000",
    ]


# --- the draft ---------------------------------------------------------------------------------


def front(text):
    head = text.split("---\n")[1]
    return dict(
        (k.strip(), v.strip()) for k, v in (line.split(":", 1) for line in head.splitlines())
    )


def test_the_draft_fills_what_the_trace_knows(repo, tmp_path):
    bad = repo.merge_pr("HIR-1: add d", {"app/core.py": "a = 1\nb = 2\nc = 3\nd = a / b\n"})
    fix = repo.merge_pr("HIR-2: fix d", {"app/core.py": "a = 1\nb = 2\nc = 3\nd = a / max(b, 1)\n"})
    ticket = {
        "id": "HIR-2",
        "title": "Division by zero on d",
        "labels": ["Bug"],
        "description": "Sentry error",
    }
    logs = []
    path = bt.run(repo.tracer(), ticket, fix, root=repo.path, write=True, log=logs.append)
    text = path.read_text()
    f = front(text)
    assert f["introduced_in"] == f'"#{bad}"'
    assert f["found_by"] == "sentry"
    assert f["missed_by_runs"] == "[]"
    assert f["files"] == "[app/core.py]"
    assert f["area"] == bt.TODO
    assert f"No recorded review run of #{bad}" in text
    assert path.parent.name == "drafts" and "-hir-2-division-by-zero-on-d" in path.name
    for key in (
        "id",
        "introduced_in",
        "found_in",
        "found_by",
        "missed_by_runs",
        "area",
        "category",
        "severity",
        "files",
        "detectable_from_diff",
    ):
        assert key in f
    # A second run changes nothing.
    assert bt.run(repo.tracer(), ticket, fix, root=repo.path, write=True, log=logs.append) is None
    assert "already has" in logs[-1]


def test_the_draft_says_when_the_change_was_not_found(repo):
    repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 5\nc = 3\n"})
    fix = repo.merge_pr("HIR-2: add", {"app/core.py": "a = 1\nb = 5\nc = 3\nguard = 1\n"})
    ticket = {"id": "HIR-2", "title": "t", "labels": ["Bug"]}
    path = bt.run(repo.tracer(), ticket, fix, root=repo.path, write=True, log=lambda m: None)
    text = path.read_text()
    assert front(text)["introduced_in"] == bt.TODO
    assert "not found: the fix only added lines" in text


def test_a_ticket_that_is_not_a_bug_is_left_alone(repo):
    fix = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 2\nb = 2\nc = 3\n"})
    logs = []
    assert (
        bt.run(
            repo.tracer(),
            {"id": "HIR-1", "labels": ["Feature"]},
            fix,
            root=repo.path,
            write=True,
            log=logs.append,
        )
        is None
    )
    assert "not labelled Bug" in logs[0]
    assert not (repo.path / bt.DRAFTS).exists()


@pytest.mark.parametrize(
    "text, want",
    [
        ("Sentry issue PYTHON-12", "sentry"),
        ("The robot visitor saw the page fail", "robot visitor"),
        ("Found in the daily data-quality audit", "audit"),
        ("A user wrote in", "not recorded"),
        # HIR-1199: the two origins that had no match, and a passing mention of the audit.
        ("Chandler saw it on his phone.", "Chandler"),
        ("Found while fixing #812.", "another fix"),
        ("Chandler reported this in chat. Not in scope: the weekly audit.", "Chandler"),
        ("Not in scope: the weekly audit.", "not recorded"),
        ("The daily audit of 2026-12-18 found two openings listed twice", "audit"),
        ("The audit of 18 Dec found two openings listed twice", "audit"),
        ("The daily audit of 18 December found X", "audit"),
        ("Not in scope: the data-quality audit.", "not recorded"),
        ("Not in scope: the weekly data-quality audit; that stays as is.", "not recorded"),
        ("Found in the daily data-quality audit of 2026-12-18", "audit"),
        # The audit's own wordings from past PR bodies and decisions (HIR-1199 review).
        ("Wrong hours and work mode found by the 17 December audit (HIR-998).", "audit"),
        ("Found by the 18 Dec data-quality audit.", "audit"),
        ("The daily data-quality audit of 2026-12-05 (HIR-646) found about 30 roles", "audit"),
        ("The audit (HIR-646) found two openings listed twice", "audit"),
        # Another finder before the audit must keep the credit (HIR-1199 review).
        ("Found by Chandler before the audit ran.", "Chandler"),
        ("Found in review before the audit.", "later review"),
        ("Seen by Chandler before the audit.", "Chandler"),
    ],
)
def test_found_by_comes_from_the_ticket(text, want):
    assert bt.found_by({"title": "t", "description": text}) == want


def test_an_audit_label_names_the_audit():
    assert bt.found_by({"title": "t", "description": "", "labels": ["Bug", "Audit"]}) == "audit"


def test_every_by_hand_command_in_the_docstring_parses():
    # HIR-1199: the documented command carried a `--print` flag the script never had, so
    # copying it failed. argparse exits on an unknown flag; every documented line must parse.
    commands = [
        ln.split("#")[0].split() for ln in bt.__doc__.splitlines() if "scripts/bug_trace.py" in ln
    ]
    assert len(commands) == 2
    for words in commands:
        bt.parser().parse_args(words[words.index("scripts/bug_trace.py") + 1 :])


def test_ticket_from_the_branch_or_title():
    assert bt.ticket_from_pr("x", "chandlershortlidge/hir-485-get-job") == "HIR-485"
    assert bt.ticket_from_pr("HIR-786: register the function", "claude/jolly-planck") == "HIR-786"
    assert bt.ticket_from_pr("no ticket", "main") is None


def test_removed_ranges_reads_old_side_hunks():
    diff = (
        "--- a/app/x.py\n+++ b/app/x.py\n@@ -3,2 +3,2 @@\n-a\n-b\n+c\n+d\n@@ -9,0 +10,1 @@\n+e\n"
        "--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1 +1 @@\n-x\n+y\n"
        "--- /dev/null\n+++ b/app/new.py\n@@ -0,0 +1 @@\n+z\n"
        "--- a/app/y.py\n+++ b/app/y.py\n@@ -7 +7 @@\n-p\n+q\n"
    )
    assert bt.removed_ranges(diff) == {"app/x.py": [(3, 2)], "app/y.py": [(7, 1)]}


def test_the_ticket_is_read_from_linear():
    sent = []

    def post(payload):
        sent.append(payload)
        return {
            "data": {
                "issue": {
                    "identifier": "HIR-485",
                    "title": "get_job lists skills apart",
                    "description": None,
                    "labels": {"nodes": [{"name": "Bug"}, {"name": "autopilot"}]},
                    "attachments": {
                        "nodes": [
                            {"url": "https://github.com/o/r/pull/303"},
                            {"url": "https://example.com/not-a-pr"},
                        ]
                    },
                }
            }
        }

    t = bt.linear_ticket("key", "HIR-485", post=post)
    assert t == {
        "id": "HIR-485",
        "title": "get_job lists skills apart",
        "description": "",
        "labels": ["Bug", "autopilot"],
        "prs": [303],
    }
    assert sent[0]["variables"] == {"id": "HIR-485"}


# --- fixes from review ----------------------------------------------------------------------------


def test_the_workflow_checkout_keeps_no_token_so_the_push_uses_undo_pr_token():
    import yaml

    wf = yaml.safe_load((bt.ROOT / ".github/workflows/bug-trace.yml").read_text())
    steps = wf["jobs"]["trace"]["steps"]
    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout"))
    w = checkout.get("with", {})
    assert w.get("persist-credentials") is False or "UNDO_PR_TOKEN" in str(w.get("token"))
    push = next(s for s in steps if "git push" in s.get("run", ""))
    assert "UNDO_PR_TOKEN" in str(push["env"])


def test_a_behaviour_commit_that_mentions_black_is_still_the_cause(repo):
    repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 5\nc = 3\n"}, n=1)
    bad = repo.merge_pr(
        "HIR-738: pill",
        {"app/core.py": "a = 1\nb = 99\nc = 3\n"},
        commit_msg="HIR-738 step 1: the row's match pill becomes a tiny near-black ring",
        n=2,
    )
    fix = repo.merge_pr("HIR-3: fix", {"app/core.py": "a = 1\nb = 2\nc = 3\n"}, n=3)
    assert bt.introducing(repo.tracer(), fix)["main"] == bad


def test_commits_in_the_blame_ignore_list_are_looked_past(repo):
    bad = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb  =  9\nc = 3\n"})
    repo.merge_pr(
        "HIR-2: tidy", {"app/core.py": "a = 1\nb = 9\nc = 3\n"}, commit_msg="HIR-2: tidy up"
    )
    tidy = repo.git("log", "-1", "--format=%H", "main^2").strip()
    repo.write(".git-blame-ignore-revs", f"# formatting\n{tidy}\n")
    repo.commit("ignore list")
    fix = repo.merge_pr("HIR-3: fix", {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    assert bt.introducing(repo.tracer(), fix)["main"] == bad


def squash(repo, n, title, changes):
    for rel, text in changes.items():
        repo.write(rel, text)
    repo.commit(f"{title} (#{n})")
    return n


def test_a_squash_merged_cause_counts_as_its_pull_request(repo):
    one = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 10\nb = 2\nc = 3\nd = 4\ne = 5\n"}, n=1)
    bad = squash(repo, 527, "HIR-9: y", {"app/core.py": "a = 10\nb = 20\nc = 30\nd = 40\ne = 50\n"})
    fix = repo.merge_pr("HIR-3: fix", {"app/core.py": "a = 0\nb = 0\nc = 0\nd = 0\ne = 0\n"}, n=600)
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] == bad
    assert [(c["pr"], c["lines"]) for c in r["candidates"]] == [(bad, 4), (one, 1)]


def test_a_squash_merged_fix_is_found(repo):
    bad = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 9\nc = 3\n"})
    fix = squash(repo, 44, "HIR-2: fix b", {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    assert bt.introducing(repo.tracer(), fix)["main"] == bad


def test_lines_from_no_pull_request_are_counted_and_said(repo):
    bad = repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 9\nc = 3\n"})
    repo.write("app/core.py", "a = 1\nb = 9\nc = 7\n")
    repo.commit("a commit straight on main")
    fix = repo.merge_pr("HIR-2: fix", {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] == bad and r["unmapped"] == 1
    text = bt.draft({"id": "HIR-2", "title": "t"}, r, [])
    assert "1 more line(s) came from commits with no pull request number" in text


def test_a_rename_blames_only_the_changed_line(repo):
    body = "".join(f"x{i} = {i}\n" for i in range(40))
    repo.merge_pr("HIR-1: module", {"app/mod.py": body})
    bad = repo.merge_pr("HIR-2: bug", {"app/mod.py": body.replace("x7 = 7", "x7 = -7")})
    repo.git("switch", "-q", "-c", "o/hir-3-x")
    repo.git("mv", "app/mod.py", "app/module.py")
    repo.write("app/module.py", body)
    repo.commit("HIR-3: rename and fix")
    repo.git("switch", "-q", "main")
    repo.git(
        "merge",
        "-q",
        "--no-ff",
        "o/hir-3-x",
        "-m",
        "Merge pull request #3 from o/hir-3-x",
        "-m",
        "HIR-3: fix",
    )
    r = bt.introducing(repo.tracer(), 3)
    assert r["main"] == bad
    assert [(c["pr"], c["lines"]) for c in r["candidates"]] == [(bad, 1)]


def test_a_file_deleted_whole_is_not_blamed():
    diff = "--- a/app/gone.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-x\n-y\n--- a/app/y.py\n+++ b/app/y.py\n@@ -7 +7 @@\n-p\n+q\n"
    assert bt.removed_ranges(diff) == {"app/y.py": [(7, 1)]}


# --- fixes from the second review ---------------------------------------------------------------


def test_a_send_back_that_names_the_fixed_file_in_its_text_flagged_it():
    # The shape the recorder writes from a GitHub comment: `file` empty, the path in the claim.
    run = {
        "id": "pr839-r1-reviewer-sent_back-054140",
        "pr": 839,
        "verdict": "sent_back",
        "findings": [
            {"file": None, "claim": "**Input:** any Bug fix merges."},
            {"file": None, "claim": "`COSMETIC` (`scripts/bug_trace.py` line 60) matches `black`"},
        ],
    }
    out = bt.review_runs(Runs([run]), 839, ["scripts/bug_trace.py", ".github/workflows/x.yml"])
    assert out == [("pr839-r1-reviewer-sent_back-054140", "sent_back", True)]
    # a longer path that only ends with the fixed file's name is another file
    assert bt.flagged(run, ["bug_trace.py"]) is False
    assert bt.flagged(run, ["app/other.py"]) is False


def test_a_run_that_did_not_pass_and_names_no_file_is_not_a_miss(repo):
    runs = Runs(
        [
            rec("pr1-r1-reviewer-needs_chandler-1", 1, "needs_chandler"),
            {
                "id": "pr1-r2-reviewer-sent_back-2",
                "pr": 1,
                "verdict": "sent_back",
                "findings": [{"file": None, "claim": "The description lacks a section."}],
            },
            rec("pr1-r3-reviewer-pass-3", 1, "pass"),
        ]
    )
    got = bt.review_runs(runs, 1, ["app/core.py"])
    assert [flag for _, _, flag in got] == [None, None, False]
    repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 9\nc = 3\n"})
    fix = repo.merge_pr("HIR-2: fix", {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    text = bt.draft({"id": "HIR-2", "title": "t"}, bt.introducing(repo.tracer(), fix), got)
    assert front(text)["missed_by_runs"] == "[pr1-r3-reviewer-pass-3]"
    assert "- pr1-r1-reviewer-needs_chandler-1: needs_chandler, cannot tell" in text
    assert "- pr1-r3-reviewer-pass-3: pass, did not flag it" in text


def test_the_draft_pull_request_passes_the_paperwork_check():
    import yaml

    import paperwork_check

    body = bt.pr_body("HIR-485", 303)
    assert paperwork_check.missing_sections(body) == []
    found, _ = paperwork_check.problems(
        {
            "head": {"ref": "bug-memory/hir-485"},
            "title": "HIR-485: draft bug-memory note (traced from #303)",
            "body": body,
            "mergeable": True,
            "mergeable_state": "clean",
        },
        [{"sha": "a" * 40, "commit": {"message": "HIR-485: draft bug-memory note"}}],
        [{"filename": "bug-memory/drafts/2026-11-01-hir-485-x.md", "patch": "@@ -0,0 +1 @@\n+x"}],
        {"labels": {"nodes": [{"name": "Bug"}, {"name": "autopilot"}]}, "description": ""},
    )
    assert found == []
    # and that body is the one the workflow posts
    wf = yaml.safe_load((bt.ROOT / ".github/workflows/bug-trace.yml").read_text())
    steps = wf["jobs"]["trace"]["steps"]
    trace = next(s for s in steps if s.get("id") == "trace")
    post = next(s for s in steps if "git push" in s.get("run", ""))
    assert '--body-out "$RUNNER_TEMP/body.md"' in trace["run"]
    assert 'body=@"$RUNNER_TEMP/body.md"' in post["run"]
    assert '> "$RUNNER_TEMP/body.md"' not in post["run"]


def test_the_body_is_written_only_with_a_draft(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("LINEAR_API_KEY", "k")
    monkeypatch.setattr(
        bt,
        "linear_ticket",
        lambda key, tid: {"id": tid, "title": "t", "labels": ["Bug"], "prs": []},
    )
    repo.merge_pr("HIR-1: x", {"app/core.py": "a = 1\nb = 9\nc = 3\n"})
    fix = repo.merge_pr("HIR-2: fix", {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    tracer = repo.tracer()
    monkeypatch.setattr(bt, "Git", lambda: tracer)
    monkeypatch.setattr(bt, "ROOT", repo.path)
    body = tmp_path / "out" / "body.md"
    body.parent.mkdir()
    args = ["--ticket", "HIR-2", "--fix-pr", str(fix), "--body-out", str(body)]
    assert bt.main(args) == 0 and not body.exists()  # shown only: nothing written
    assert bt.main([*args, "--write"]) == 0
    assert "## How to revert" in body.read_text() and "fix #2" in body.read_text()


def test_a_line_reformatted_twice_goes_to_the_change_that_wrote_it(repo):
    start = "a = 1\nb = 2\nc = 3\n"
    bad = repo.merge_pr("HIR-1: add d", {"app/core.py": start + "d=a/b\n"})
    repo.merge_pr("HIR-2: tidy", {"app/core.py": start + "d = a/b\n"}, commit_msg="HIR-2: tidy up")
    listed = repo.git("log", "-1", "--format=%H", "main^2").strip()
    repo.write(".git-blame-ignore-revs", f"# formatting\n{listed}\n{'0' * 40}\n")
    repo.commit("ignore list")
    repo.merge_pr(
        "HIR-3: format",
        {"app/core.py": start + "d = a / b\n"},
        commit_msg="HIR-3: ruff format the files the review named",
    )
    fix = repo.merge_pr("HIR-4: fix", {"app/core.py": start + "d = a / max(b, 1)\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] == bad
    assert [c["pr"] for c in r["candidates"]] == [bad]


def test_a_changed_sql_comment_does_not_hide_the_rest_of_the_file(repo):
    v1 = "-- jobs table\ncreate table jobs (\n  id int\n);\n" + "-- pad\n" * 6
    v2 = v1 + "alter table jobs add a int;\nalter table jobs add b int;\n"
    v2 += "alter table jobs add c int;\nalter table jobs add d int;\n"
    one = repo.merge_pr("HIR-1: table", {"app/migrations/001.sql": v1})
    two = repo.merge_pr("HIR-2: columns", {"app/migrations/001.sql": v2})
    fixed = v2.replace("-- jobs table", "-- the jobs table").replace(" int;", " bigint;")
    fix = repo.merge_pr("HIR-3: fix", {"app/migrations/001.sql": fixed})
    r = bt.introducing(repo.tracer(), fix)
    assert [(c["pr"], c["lines"]) for c in r["candidates"]] == [(two, 4), (one, 1)]


def test_removed_ranges_reads_headers_only_outside_a_hunk():
    diff = (
        "diff --git a/app/q.sql b/app/q.sql\n--- a/app/q.sql\n+++ b/app/q.sql\n"
        "@@ -1 +1 @@\n--- jobs table\n+++ the jobs table\n@@ -9,2 +9,2 @@\n-a\n-b\n+c\n+d\n"
        "\\ No newline at end of file\n"
        "diff --git a/app/y.py b/app/y.py\n--- a/app/y.py\n+++ b/app/y.py\n@@ -7 +7 @@\n-p\n+q\n"
    )
    assert bt.removed_ranges(diff) == {"app/q.sql": [(1, 1), (9, 2)], "app/y.py": [(7, 1)]}


def test_a_tie_goes_to_the_later_merge_whatever_the_time_zone(repo, monkeypatch):
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-12-01T10:00:00+01:00")
    repo.merge_pr("HIR-1: x", {"app/core.py": "a = 10\nb = 2\nc = 3\n"})
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-12-01T09:30:00+00:00")  # half an hour later
    later = repo.merge_pr("HIR-2: y", {"app/core.py": "a = 10\nb = 20\nc = 3\n"})
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    fix = repo.merge_pr("HIR-3: fix", {"app/core.py": "a = 1\nb = 2\nc = 3\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert [(c["pr"], c["lines"]) for c in r["candidates"]] == [(later, 1), (1, 1)]
    assert r["main"] == later


def test_a_fix_that_only_changes_notes_says_so(repo):
    repo.merge_pr("HIR-1: skill", {".claude/skills/x/SKILL.md": "do this\nthen that\n"})
    fix = repo.merge_pr("HIR-2: fix", {".claude/skills/x/SKILL.md": "do this\nthen the other\n"})
    r = bt.introducing(repo.tracer(), fix)
    assert r["main"] is None
    assert r["note"].startswith("not found: the fix only changed notes or instruction files")
    assert "only added lines" not in r["note"]
