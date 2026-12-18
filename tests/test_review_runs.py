"""review_runs: one permanent record per live review, and a daily summary (HIR-1037).

Real throwaway git repositories stand in for GitHub; no model, no network.
"""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("review_runs", ROOT / "scripts" / "review_runs.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)

PR = {"number": 790, "base": {"sha": "abc123"}}
FILES = [
    {"filename": "bug-memory/INDEX.md", "additions": 20, "deletions": 0},
    {"filename": "app/queries.py", "additions": 5, "deletions": 2},
]


@pytest.fixture
def remote(tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    return str(bare)


def sent_back_comment(at="2026-12-17T20:10:00Z"):
    body = (
        "**Review: sent back**\n\nFixes:\n"
        "1. In `app/queries.py:42` the count query never registers hr_has_words.\n"
        "2. Add a test that a blank company name is stored as no company.\n"
    )
    return {"body": body, "created_at": at}


def labeled(at, name="sent-back"):
    return {"event": "labeled", "label": {"name": name}, "created_at": at}


def pass_record():
    return rr.from_github(PR, FILES, [], [], "review-passed", "2026-12-17T20:30:00Z")


def test_a_pass_has_a_record(remote):
    rec = pass_record()
    assert rr.append(remote, rec) == "written"
    stored = rr.read_day(remote, "2026-12-17")
    assert len(stored) == 1
    r = stored[0]
    assert (r["pr"], r["round"], r["verdict"], r["role"], r["source"]) == (
        790,
        1,
        "pass",
        "reviewer",
        "github",
    )
    assert r["findings"] == []
    assert r["diff_loc"] == 27 and r["files"] == ["bug-memory/INDEX.md", "app/queries.py"]
    assert r["base_commit"] == "abc123"


def test_a_send_back_has_a_record_with_its_findings(remote):
    rec = rr.from_github(
        PR,
        FILES,
        [sent_back_comment()],
        [labeled("2026-12-17T20:10:30Z")],
        "sent-back",
        "2026-12-17T20:10:30Z",
    )
    rr.append(remote, rec)
    r = rr.read_day(remote, "2026-12-17")[0]
    assert (r["verdict"], r["round"]) == ("sent_back", 1)
    assert [f["claim"][:12] for f in r["findings"]] == ["In `app/quer", "Add a test t"]
    assert r["findings"][0]["file"] == "app/queries.py" and r["findings"][0]["line"] == 42
    assert r["findings"][1]["file"] is None


def test_the_round_counts_earlier_send_backs():
    c1 = sent_back_comment("2026-12-17T19:00:00Z")
    c2 = sent_back_comment("2026-12-17T20:10:00Z")
    events = [labeled("2026-12-17T19:00:05Z"), labeled("2026-12-17T20:10:05Z")]
    passed = rr.from_github(PR, FILES, [c1, c2], events, "review-passed", "2026-12-17T20:30:00Z")
    assert passed["round"] == 3
    second = rr.from_github(PR, FILES, [c1, c2], events, "sent-back", "2026-12-17T20:10:05Z")
    assert second["round"] == 2
    first = rr.from_github(PR, FILES, [c1, c2], events, "sent-back", "2026-12-17T19:00:05Z")
    assert first["round"] == 1


def test_the_label_may_come_before_its_comment():
    """The reviewer puts the label on and posts the comment in either order (HIR-1037 review)."""
    comment = sent_back_comment("2026-12-17T20:11:00Z")  # 30 seconds after the label
    rec = rr.from_github(
        PR, FILES, [comment], [labeled("2026-12-17T20:10:30Z")], "sent-back", "2026-12-17T20:10:30Z"
    )
    assert rec["round"] == 1
    assert [f["file"] for f in rec["findings"]] == ["app/queries.py", None]


def test_a_second_send_back_does_not_take_the_first_ones_findings():
    first = {
        "body": "**Review: sent back**\n\n1. The first problem in `old/file.py:1`.\n",
        "created_at": "2026-12-17T19:00:00Z",
    }
    events = [labeled("2026-12-17T19:00:05Z"), labeled("2026-12-17T20:10:30Z")]
    # second label is on, its comment is not posted yet: no findings, and not the first round's
    rec = rr.from_github(PR, FILES, [first], events, "sent-back", "2026-12-17T20:10:30Z")
    assert (rec["round"], rec["findings"]) == (2, [])
    # once it is posted, the second record carries the second comment
    both = [first, sent_back_comment("2026-12-17T20:11:00Z")]
    rec = rr.from_github(PR, FILES, both, events, "sent-back", "2026-12-17T20:10:30Z")
    assert rec["round"] == 2 and rec["findings"][0]["file"] == "app/queries.py"


def test_the_recorder_waits_for_a_late_comment():
    events = [labeled("2026-12-17T20:10:30Z")]
    calls = []

    def fetch():
        calls.append(1)
        return ([sent_back_comment("2026-12-17T20:11:00Z")] if len(calls) >= 3 else []), events

    slept = []
    comments, _ = rr.wait_for_comment(
        fetch, "sent-back", "2026-12-17T20:10:30Z", 120, sleep=slept.append
    )
    assert len(comments) == 1 and len(calls) == 3 and slept == [5, 5]


def test_the_recorder_gives_up_waiting_and_records_without_findings():
    slept = []
    comments, events = rr.wait_for_comment(
        lambda: ([], [labeled("2026-12-17T20:10:30Z")]),
        "sent-back",
        "2026-12-17T20:10:30Z",
        10,
        sleep=slept.append,
    )
    assert comments == [] and slept == [5, 5]


def test_a_pass_does_not_wait():
    slept = []
    rr.wait_for_comment(
        lambda: ([], []), "review-passed", "2026-12-17T20:30:00Z", 120, sleep=slept.append
    )
    assert slept == []


def test_a_record_is_never_overwritten(remote):
    rec = pass_record()
    assert rr.append(remote, rec) == "written"
    changed = dict(rec, findings=[{"claim": "changed my mind"}])
    assert rr.append(remote, changed) == "exists"
    assert rr.read_day(remote, "2026-12-17")[0]["findings"] == []


def test_two_runs_on_one_day_both_stay(remote):
    rr.append(remote, pass_record())
    rr.append(
        remote,
        rr.from_github(
            dict(PR, number=791), FILES, [], [], "review-passed", "2026-12-17T21:00:00Z"
        ),
    )
    assert [r["pr"] for r in rr.read_day(remote, "2026-12-17")] == [790, 791]


def _racing_checkout(monkeypatch, remote, others):
    """Each clone `append` makes is followed by another run pushing its own record first."""
    real, pending = rr._checkout, list(others)

    def checkout(url, tmp):
        found = real(url, tmp)
        if pending:
            other = pending.pop(0)
            monkeypatch.setattr(rr, "_checkout", real)
            assert rr.append(remote, other) == "written"
            monkeypatch.setattr(rr, "_checkout", checkout)
        return found

    monkeypatch.setattr(rr, "_checkout", checkout)


def test_a_record_survives_another_run_pushing_first(remote, monkeypatch):
    rr.append(remote, pass_record())  # the branch exists
    mine = rr.from_github(
        {**PR, "number": 791}, FILES, [], [], "review-passed", "2026-12-17T20:31:00Z"
    )
    other = rr.from_github(
        {**PR, "number": 792}, FILES, [], [], "review-passed", "2026-12-17T20:31:00Z"
    )
    _racing_checkout(monkeypatch, remote, [other])
    pauses = []
    assert rr.append(remote, mine, sleep=pauses.append) == "written"
    assert pauses == [1]
    assert sorted(r["pr"] for r in rr.read_day(remote, "2026-12-17")) == [790, 791, 792]


def test_a_record_survives_five_lost_races_in_a_row(remote, monkeypatch):
    rr.append(remote, pass_record())
    mine = rr.from_github(
        {**PR, "number": 791}, FILES, [], [], "review-passed", "2026-12-17T20:31:00Z"
    )
    others = [
        rr.from_github({**PR, "number": n}, FILES, [], [], "review-passed", "2026-12-17T20:31:00Z")
        for n in range(800, 805)
    ]
    _racing_checkout(monkeypatch, remote, others)
    pauses = []
    assert rr.append(remote, mine, sleep=pauses.append) == "written"
    assert pauses == [1] * 5
    assert len(rr.read_day(remote, "2026-12-17")) == 7


def test_a_second_role_needs_no_change():
    rec = rr.make_record(
        pr=790,
        round=1,
        ended_at="2026-12-17T20:30:00Z",
        started_at="2026-12-17T20:20:00Z",
        role="bug_hunter",
        verdict="pass",
        inputs_seen=["diff", "pr_body"],
        model="m",
        tokens=1234,
    )
    assert rec["role"] == "bug_hunter" and rec["duration_s"] == 600
    assert "bug_hunter" in rec["id"]


@pytest.mark.parametrize(
    "change",
    [
        {"verdict": "maybe"},
        {"role": "Bug Hunter"},
        {"round": 0},
        {"inputs_seen": []},
        {"source": "guess"},
        {"findings": [{"file": "a.py"}]},
        {"pr": "790"},
    ],
)
def test_a_bad_record_is_refused(change):
    rec = dict(pass_record(), **change)
    with pytest.raises(rr.BadRecord):
        rr.validate(rec)


def test_github_records_say_they_do_not_know_what_the_reviewer_saw():
    assert pass_record()["inputs_seen"] == rr.UNKNOWN_INPUTS


def test_the_daily_summary_counts_runs(remote):
    rr.append(remote, pass_record())
    rr.append(
        remote,
        rr.from_github(
            PR,
            FILES,
            [sent_back_comment()],
            [labeled("2026-12-17T20:10:30Z")],
            "sent-back",
            "2026-12-17T20:10:30Z",
        ),
    )
    rr.append(
        remote,
        rr.make_record(
            pr=792,
            round=1,
            role="reviewer",
            verdict="needs_chandler",
            source="reviewer",
            started_at="2026-12-17T10:00:00Z",
            ended_at="2026-12-17T10:12:00Z",
            inputs_seen=["diff"],
        ),
    )
    assert rr.write_summary(remote, "2026-12-17") == "written"
    assert rr.write_summary(remote, "2026-12-17") == "unchanged"
    clone = Path(remote).parent / "look"
    subprocess.run(["git", "clone", "-q", "--branch", rr.BRANCH, remote, str(clone)], check=True)
    text = (clone / "summary" / "latest.md").read_text()
    assert "- Runs: 3" in text and "- Passed: 1" in text and "- Sent back: 1" in text
    assert "- Sent to Chandler: 1" in text and "12.0 minutes (of 1 runs" in text
    assert text == (clone / "summary" / "2026-12-17.md").read_text()


def test_an_empty_day_summarizes_to_zero():
    text = rr.summarize("2026-12-18", [])
    assert "- Runs: 0" in text and "not recorded" in text


def test_no_branch_means_nothing_to_summarize(remote):
    assert rr.read_day(remote, "2026-12-17") == []
    assert rr.write_summary(remote, "2026-12-17") == "no-branch"


def test_the_stored_file_is_plain_json(remote):
    rr.append(remote, pass_record())
    clone = Path(remote).parent / "look"
    subprocess.run(["git", "clone", "-q", "--branch", rr.BRANCH, remote, str(clone)], check=True)
    [f] = list((clone / "runs" / "2026-12-17").glob("*.json"))
    assert json.loads(f.read_text())["id"] == f.stem


REAL_SHAPE = """**Review: sent back**

One fix. Everything else checked out.

Fixes:

1. In `app/queries.py:42` the count query never registers hr_has_words.
2. Add a test that a blank company name is stored as no company.

Not a fix, for information: the checks were still queued.

Rule changes:

* A new workflow runs every time a pull request gets a label.
* It changes no label, verdict or merge.

"Done when":

* 24 hours of real review runs are stored: not met yet.
* The reviewer's decisions unchanged: met.

---
_Generated by Claude Code_
"""


def test_only_the_fix_list_counts_as_findings():
    found = rr.findings_from_comment(REAL_SHAPE)
    assert [f["claim"][:16] for f in found] == ["In `app/queries.", "Add a test that "]
    assert found[0]["file"] == "app/queries.py" and found[0]["line"] == 42


def test_a_bold_fix_heading_and_a_later_list_are_handled():
    body = (
        "**Review: sent back**\n\nOne fix, then a fresh review.\n\n"
        "**Fix (the check that failed: a bad signature is rejected)**\n\n"
        "1. A non-ASCII header gives a 500.\n2. Add a test for it.\n\n"
        '**The ticket\'s "Done when", item by item**\n\n'
        "- The test alarm starts a run: not met yet.\n- A bad signature is rejected: not met.\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(body)] == [
        "A non-ASCII header gives a 500.",
        "Add a test for it.",
    ]


def test_without_a_fix_heading_the_first_list_is_used():
    body = "**Review: sent back**\n\n1. First problem.\n2. Second problem.\n\nRule changes:\n\n* A workflow.\n"
    assert [f["claim"] for f in rr.findings_from_comment(body)] == [
        "First problem.",
        "Second problem.",
    ]


def test_a_send_back_record_from_a_real_shaped_comment_has_two_findings():
    comment = {"body": REAL_SHAPE, "created_at": "2026-12-17T20:11:00Z"}
    rec = rr.from_github(
        PR, FILES, [comment], [labeled("2026-12-17T20:10:30Z")], "sent-back", "2026-12-17T20:10:30Z"
    )
    assert len(rec["findings"]) == 2
