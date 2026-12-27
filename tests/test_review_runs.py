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


def pass_record():
    return rr.from_github(PR, FILES, [], "review-passed", "2026-12-17T20:30:00Z")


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
    passed = rr.from_github(PR, FILES, [c1, c2], "review-passed", "2026-12-17T20:30:00Z")
    assert passed["round"] == 3
    assert rr.from_github(PR, FILES, [c1, c2], "sent-back", "2026-12-17T20:10:00Z")["round"] == 2
    assert rr.from_github(PR, FILES, [c1, c2], "sent-back", "2026-12-17T19:00:00Z")["round"] == 1


def test_a_second_send_back_is_round_two_with_its_own_findings():
    """The sent-back label stays on between rounds, so only the comment shows a second send-back."""
    first = {
        "body": "**Review: sent back**\n\nFixes:\n\n1. The first problem in `old/file.py:1`.\n",
        "created_at": "2026-12-17T19:00:00Z",
    }
    second = sent_back_comment("2026-12-17T20:10:00Z")
    rec = rr.from_github(PR, FILES, [first, second], "sent-back", "2026-12-17T20:10:00Z")
    assert rec["round"] == 2
    assert [f["file"] for f in rec["findings"]] == ["app/queries.py", None]
    after = rr.from_github(PR, FILES, [first, second], "review-passed", "2026-12-17T20:40:00Z")
    assert (after["round"], after["findings"]) == (3, [])


def test_a_send_back_with_no_comment_is_refused():
    with pytest.raises(rr.BadRecord):
        rr.from_github(PR, FILES, [], "sent-back", "2026-12-17T20:10:00Z")


def test_one_send_back_is_stored_once(remote):
    c = sent_back_comment("2026-12-17T20:10:00Z")
    assert (
        rr.append(remote, rr.from_github(PR, FILES, [c], "sent-back", "2026-12-17T20:10:00Z"))
        == "written"
    )
    assert (
        rr.append(remote, rr.from_github(PR, FILES, [c], "sent-back", "2026-12-17T20:10:00Z"))
        == "exists"
    )
    assert len(rr.read_day(remote, "2026-12-17")) == 1


def test_the_workflow_records_send_backs_from_the_comment_not_the_label():
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "review-runs.yml").read_text())
    triggers = wf.get("on", wf.get(True))
    assert triggers["issue_comment"]["types"] == ["created"]
    cond = wf["jobs"]["record"]["if"]
    assert "'**Review: sent back**'" in cond and "author_association" in cond
    assert '["review-passed","needs-chandler"]' in cond and '"sent-back"' not in cond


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
        rr.from_github(dict(PR, number=791), FILES, [], "review-passed", "2026-12-17T21:00:00Z"),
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
    mine = rr.from_github({**PR, "number": 791}, FILES, [], "review-passed", "2026-12-17T20:31:00Z")
    other = rr.from_github(
        {**PR, "number": 792}, FILES, [], "review-passed", "2026-12-17T20:31:00Z"
    )
    _racing_checkout(monkeypatch, remote, [other])
    pauses = []
    assert rr.append(remote, mine, sleep=pauses.append) == "written"
    assert pauses == [1]
    assert sorted(r["pr"] for r in rr.read_day(remote, "2026-12-17")) == [790, 791, 792]


def test_a_record_survives_five_lost_races_in_a_row(remote, monkeypatch):
    rr.append(remote, pass_record())
    mine = rr.from_github({**PR, "number": 791}, FILES, [], "review-passed", "2026-12-17T20:31:00Z")
    others = [
        rr.from_github({**PR, "number": n}, FILES, [], "review-passed", "2026-12-17T20:31:00Z")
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
    rec = rr.from_github(PR, FILES, [comment], "sent-back", "2026-12-17T20:11:00Z")
    assert len(rec["findings"]) == 2


# --- the reviewer's own record (HIR-1044) ------------------------------------------------

# The bug hunter's comment, as its instructions have it end (HIR-1041).
HUNT_COMMENT = {
    "body": (
        "**Bug hunt: none found** at 1a2b3c\n\nChecked: the count query and the list query.\n\n"
        "Bug memory: loaded HIR-786, by-area/search; used HIR-786\n"
    ),
    "created_at": "2026-12-17T19:50:00Z",
}

# What the reviewer writes when it finishes: this stands in for the model's output.
REVIEWER_REPORT = {
    "pr": 790,
    "round": 1,
    "verdict": "SENT BACK",
    "started_at": "2026-12-17T20:00:00Z",
    "ended_at": "2026-12-17T20:10:00Z",
    "model": "claude-opus-5-5",
    "effort": "high",
    "tokens": None,
    "inputs_seen": ["diff", "pr_body", "checks", "ticket"],
    "findings": [
        {"file": "app/queries.py", "line": 42, "claim": "The count query never registers it."},
        {"claim": "Add a test that a blank company name is stored as no company."},
    ],
}


def test_a_review_writes_a_record_of_what_it_was_given(remote, tmp_path, monkeypatch):
    """The reviewer's report goes through the command it runs; GitHub is mocked."""
    report = tmp_path / "report.json"
    report.write_text(json.dumps(REVIEWER_REPORT))
    calls = []

    def gh(path, pages=False):
        calls.append(path)
        if path.endswith("/comments"):
            return [HUNT_COMMENT]
        return FILES if path.endswith("/files") else PR

    monkeypatch.setattr(rr, "_gh", gh)
    assert (
        rr.main(["from-reviewer", "--file", str(report), "--repo", "O/R", "--remote", remote]) == 0
    )
    assert calls == [
        "repos/O/R/pulls/790",
        "repos/O/R/pulls/790/files",
        "repos/O/R/issues/790/comments",
    ]
    [r] = rr.read_day(remote, "2026-12-17")
    assert r["source"] == "reviewer"
    assert r["inputs_seen"] == ["diff", "pr_body", "checks", "ticket"]
    assert (r["model"], r["effort"], r["duration_s"]) == ("claude-opus-5-5", "high", 600)
    assert (r["verdict"], r["label"], r["round"]) == ("sent_back", "sent-back", 1)
    assert [(f["file"], f["line"]) for f in r["findings"]] == [("app/queries.py", 42), (None, None)]
    assert r["files"] == ["bug-memory/INDEX.md", "app/queries.py"] and r["diff_loc"] == 27
    assert r["bug_memory"] == {"loaded": ["HIR-786", "by-area/search"], "used": ["HIR-786"]}


@pytest.mark.parametrize(
    "word,verdict",
    [
        ("MERGED", "pass"),
        ("MERGING", "pass"),
        ("SENT BACK", "sent_back"),
        ("NEEDS CHANDLER", "needs_chandler"),
    ],
)
def test_the_reviewers_reply_word_is_its_verdict(word, verdict):
    rec = rr.from_reviewer(dict(REVIEWER_REPORT, verdict=word), PR, FILES, "2026-12-17T20:10:00Z")
    assert rec["verdict"] == verdict


def test_a_reviewer_report_without_its_end_time_ends_now():
    report = {k: v for k, v in REVIEWER_REPORT.items() if k != "ended_at"}
    rec = rr.from_reviewer(report, PR, FILES, "2026-12-17T20:05:00Z")
    assert rec["ended_at"] == "2026-12-17T20:05:00Z" and rec["duration_s"] == 300


@pytest.mark.parametrize(
    "change",
    [{"verdict": "NO TICKET"}, {"inputs_seen": []}, {"pr": 791}, {"round": None}],
)
def test_a_bad_reviewer_report_is_refused(change):
    with pytest.raises(rr.BadRecord):
        rr.from_reviewer(dict(REVIEWER_REPORT, **change), PR, FILES, "2026-12-17T20:10:00Z")


def test_the_reviewers_record_is_the_one_used_when_both_exist(remote):
    own = rr.from_reviewer(REVIEWER_REPORT, PR, FILES, "2026-12-17T20:10:00Z")
    rebuilt = rr.from_github(PR, FILES, [sent_back_comment()], "sent-back", "2026-12-17T20:10:30Z")
    other = rr.from_github(dict(PR, number=791), FILES, [], "review-passed", "2026-12-17T21:00:00Z")
    for rec in (rebuilt, own, other):
        assert rr.append(remote, rec) == "written"
    stored = rr.read_day(remote, "2026-12-17")
    assert len(stored) == 3  # both records stay on the branch
    used = rr.prefer_reviewer(stored)
    assert sorted((r["pr"], r["source"]) for r in used) == [(790, "reviewer"), (791, "github")]
    text = rr.summarize("2026-12-17", stored)
    assert "- Runs: 2" in text and "- Sent back: 1" in text
    assert "Written by the reviewer: 1; rebuilt from GitHub: 1" in text


def test_a_github_record_of_another_round_is_kept():
    own = rr.from_reviewer(REVIEWER_REPORT, PR, FILES, "2026-12-17T20:10:00Z")
    later = rr.from_github(
        PR, FILES, [sent_back_comment()], "review-passed", "2026-12-17T21:00:00Z"
    )
    assert rr.prefer_reviewer([own, later]) == [own, later]


def test_the_reviewer_is_told_to_write_its_record():
    text = (ROOT / ".claude" / "agents" / "reviewer.md").read_text()
    assert "scripts/review_runs.py from-reviewer" in text
    assert "inputs_seen" in text and "started_at" in text
    assert "never changes your verdict" in text


def test_a_verdict_around_midnight_is_counted_once_across_two_days(remote):
    """GitHub's record lands at 23:58:40, the reviewer's at 00:06:10 the next day."""
    rebuilt = rr.from_github(PR, FILES, [], "review-passed", "2026-12-17T23:58:40Z")
    report = dict(REVIEWER_REPORT, verdict="MERGING", started_at="2026-12-17T23:50:00Z")
    report.pop("ended_at")
    own = rr.from_reviewer(report, PR, FILES, "2026-12-18T00:06:10Z")
    assert rr.append(remote, rebuilt) == "written" and rr.append(remote, own) == "written"
    clone = Path(remote).parent / "look"
    passed = 0
    for day in ("2026-12-17", "2026-12-18"):
        assert rr.write_summary(remote, day) == "written"
        if clone.exists():
            subprocess.run(["git", "-C", str(clone), "pull", "-q"], check=True)
        else:
            subprocess.run(
                ["git", "clone", "-q", "--branch", rr.BRANCH, remote, str(clone)], check=True
            )
        text = (clone / "summary" / f"{day}.md").read_text()
        passed += int(text.split("- Passed: ")[1].split("\n")[0])
    assert passed == 1
    assert "Written by the reviewer: 1" in (clone / "summary" / "2026-12-17.md").read_text()


def test_a_days_summary_ignores_the_neighbouring_days_own_runs():
    mine = rr.from_github(PR, FILES, [], "review-passed", "2026-12-17T12:00:00Z")
    before = rr.from_github(dict(PR, number=1), FILES, [], "review-passed", "2026-12-16T12:00:00Z")
    after = rr.from_github(dict(PR, number=2), FILES, [], "review-passed", "2026-12-18T12:00:00Z")
    assert "- Runs: 1" in rr.summarize("2026-12-17", [before, mine, after])


@pytest.mark.parametrize("label,verdict", [("sent-back", "sent_back"), ("review-passed", "pass")])
def test_a_refused_label_records_the_verdict_the_review_posted(label, verdict):
    """The label is refused, so the reply word is NEEDS CHANDLER; the review decided otherwise."""
    report = dict(REVIEWER_REPORT, verdict="NEEDS CHANDLER", label_refused=label)
    rec = rr.from_reviewer(report, PR, FILES, "2026-12-17T10:01:00Z")
    assert (rec["verdict"], rec["label"], rec["label_refused"]) == (verdict, None, label)


def test_a_send_back_with_its_label_refused_counts_as_one_run():
    rebuilt = rr.from_github(
        PR, FILES, [sent_back_comment("2026-12-17T10:00:00Z")], "sent-back", "2026-12-17T10:00:00Z"
    )
    report = dict(REVIEWER_REPORT, verdict="NEEDS CHANDLER", label_refused="sent-back")
    report.pop("ended_at")
    own = rr.from_reviewer(report, PR, FILES, "2026-12-17T10:01:00Z")
    text = rr.summarize("2026-12-17", [rebuilt, own])
    assert "- Runs: 1" in text and "- Sent back: 1" in text
    assert "- Sent to Chandler: 0" in text


def test_an_unknown_refused_label_is_refused():
    with pytest.raises(rr.BadRecord):
        rr.from_reviewer(
            dict(REVIEWER_REPORT, label_refused="merge"), PR, FILES, "2026-12-17T10:01:00Z"
        )


def test_the_reviewer_is_told_to_name_a_refused_label():
    text = (ROOT / ".claude" / "agents" / "reviewer.md").read_text()
    assert '"label_refused"' in text


# --- what the bug hunter read from the bug memory (HIR-1041) -------------------------------


@pytest.mark.parametrize(
    "line,expected",
    [
        (
            "Bug memory: loaded HIR-625, HIR-628, by-area/web-ui; used HIR-625",
            {"loaded": ["HIR-625", "HIR-628", "by-area/web-ui"], "used": ["HIR-625"]},
        ),
        ("**Bug memory:** loaded HIR-814; used none", {"loaded": ["HIR-814"], "used": []}),
        ("Bug memory: none matched", {"loaded": [], "used": []}),
        (
            "Bug memory: loaded HIR-625 (same file web/src/JobList.jsx), HIR-628; "
            "used HIR-625 (stale selection check)",
            {"loaded": ["HIR-625", "HIR-628"], "used": ["HIR-625"]},
        ),
        (
            "`Bug memory: loaded HIR-625, HIR-628; used HIR-625`",
            {"loaded": ["HIR-625", "HIR-628"], "used": ["HIR-625"]},
        ),
        ("`Bug memory: none matched`", {"loaded": [], "used": []}),
        (
            "Bug memory: loaded HIR-814; used none (nothing applied)",
            {"loaded": ["HIR-814"], "used": []},
        ),
        (
            "Bug memory: loaded HIR-786, bug-memory/playbook/by-category/x-y.md, unused words; "
            "used HIR-786",
            {
                "loaded": ["HIR-786", "bug-memory/playbook/by-category/x-y.md"],
                "used": ["HIR-786"],
            },
        ),
    ],
)
def test_the_hunters_bug_memory_line_is_read(line, expected):
    assert rr.parse_bug_memory(f"**Bug hunt: none found** at abc\n\n{line}\n") == expected


def test_only_the_line_the_hunt_comment_closes_with_counts():
    # HIR-1041 send-back 2: a hunt that quotes an example line in a defect is not the
    # hunter's own line; the one the comment ends with is.
    quoted = "`Bug memory: loaded HIR-625 (x), HIR-628; used HIR-625`"
    own = (
        f"**Review: sent back** (bug hunt at abc)\n\n1. The parser reads {quoted} wrong:\n"
        f"{quoted}\n\nFix it.\n\nBug memory: loaded HIR-233, HIR-236; used none\n"
        "\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_\n"
    )
    assert rr.parse_bug_memory(own) == {"loaded": ["HIR-233", "HIR-236"], "used": []}
    only_quotes = (
        f"**Review: sent back** (bug hunt at abc)\n\n**Input 2.** The line as shown:\n{quoted}\n"
        "(or `Bug memory: none matched`)\n\n**Fix:** allow backticks.\n"
        "\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_\n"
    )
    assert rr.parse_bug_memory(only_quotes) is None
    sent = {"body": only_quotes, "created_at": "2026-12-17T20:10:00Z"}
    assert rr.bug_memory_from_comments([sent]) is None


def test_a_hunt_from_before_the_bug_memory_records_nothing_known():
    assert rr.parse_bug_memory("**Bug hunt: none found** at abc\n\nChecked the query.\n") is None
    assert (
        rr.from_github(PR, FILES, [], "review-passed", "2026-12-17T20:30:00Z")["bug_memory"] is None
    )


def test_a_github_record_keeps_what_the_hunter_loaded_and_used():
    rec = rr.from_github(PR, FILES, [HUNT_COMMENT], "review-passed", "2026-12-17T20:30:00Z")
    assert rec["bug_memory"] == {"loaded": ["HIR-786", "by-area/search"], "used": ["HIR-786"]}


def test_a_hunter_send_back_carries_its_bug_memory():
    sent = {
        "body": "**Review: sent back** (bug hunt at abc)\n\n1. The count query breaks.\n\n"
        "Bug memory: loaded HIR-786; used HIR-786\n",
        "created_at": "2026-12-17T20:10:00Z",
    }
    rec = rr.from_github(PR, FILES, [sent], "sent-back", "2026-12-17T20:10:00Z")
    assert rec["bug_memory"] == {"loaded": ["HIR-786"], "used": ["HIR-786"]}


def test_the_record_reads_the_hunt_before_the_verdict_not_a_later_one():
    later = dict(
        HUNT_COMMENT,
        body="**Bug hunt: none found** at ffff\n\nBug memory: none matched\n",
        created_at="2026-12-17T21:00:00Z",
    )
    rec = rr.from_github(PR, FILES, [HUNT_COMMENT, later], "review-passed", "2026-12-17T20:30:00Z")
    assert rec["bug_memory"]["used"] == ["HIR-786"]


def test_the_reviewers_own_bug_memory_wins_over_the_comment():
    own = {"loaded": ["HIR-625"], "used": []}
    rec = rr.from_reviewer(
        dict(REVIEWER_REPORT, bug_memory=own), PR, FILES, "2026-12-17T20:10:00Z", [HUNT_COMMENT]
    )
    assert rec["bug_memory"] == own


# --- versions and the next round's marks (HIR-1158) ---------------------------------------

ROUND_TWO = dict(
    REVIEWER_REPORT,
    round=2,
    verdict="MERGED",
    findings=[],
    previous_findings=[
        {"claim": "The count query never registers it.", "outcome": "accepted"},
        {
            "claim": "Add a test that a blank company name is stored as no company.",
            "outcome": "Rejected",
            "reason": "the form never sends a blank name",
        },
    ],
)


def test_a_reviewer_record_names_the_versions_it_read(tmp_path):
    repo = tmp_path / "checkout"
    (repo / ".claude" / "agents").mkdir(parents=True)
    (repo / "bug-memory").mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    commits = {}
    for field, path in (
        ("prompt_version", ".claude/agents/reviewer.md"),
        ("playbook_version", "bug-memory/INDEX.md"),
    ):
        (repo / path).write_text(field)
        rr.git("add", path, cwd=repo)
        rr.git("commit", "-q", "-m", field, cwd=repo)
        commits[field] = rr.git("rev-parse", "--short=12", "HEAD", cwd=repo).stdout.strip()
    (repo / "README.md").write_text("later")
    rr.git("add", "README.md", cwd=repo)
    rr.git("commit", "-q", "-m", "unrelated", cwd=repo)
    versions = rr.checkout_versions(str(repo))
    assert versions == commits
    rec = rr.from_reviewer(REVIEWER_REPORT, PR, FILES, "2026-12-17T20:10:00Z", versions=versions)
    assert rec["prompt_version"] == commits["prompt_version"]
    assert rec["playbook_version"] == commits["playbook_version"]
    own = rr.from_reviewer(
        dict(REVIEWER_REPORT, prompt_version="feed"),
        PR,
        FILES,
        "2026-12-17T20:10:00Z",
        versions=versions,
    )
    assert own["prompt_version"] == "feed"  # what the reviewer says it read wins


def test_versions_are_none_outside_a_checkout(tmp_path):
    assert rr.checkout_versions(str(tmp_path)) == {"prompt_version": None, "playbook_version": None}


def test_a_second_round_marks_the_first_rounds_findings():
    rec = rr.from_reviewer(ROUND_TWO, PR, FILES, "2026-12-18T09:00:00Z")
    assert [(m["round"], m["outcome"]) for m in rec["previous_findings"]] == [
        (1, "accepted"),
        (1, "rejected"),
    ]
    assert rec["previous_findings"][1]["reason"] == "the form never sends a blank name"
    assert (
        rr.from_reviewer(REVIEWER_REPORT, PR, FILES, "2026-12-17T20:10:00Z")["previous_findings"]
        == []
    )


@pytest.mark.parametrize(
    "marks,rnd",
    [
        ([{"claim": "x", "outcome": "accepted"}], 1),  # round 1 has nothing before it
        ([{"claim": "x", "outcome": "maybe"}], 2),
        ([{"claim": "x", "outcome": "rejected"}], 2),  # pushed back without a reason
        ([{"outcome": "accepted"}], 2),
    ],
)
def test_a_bad_mark_is_refused(marks, rnd):
    with pytest.raises(rr.BadRecord):
        rr.from_reviewer(
            dict(ROUND_TWO, round=rnd, previous_findings=marks), PR, FILES, "2026-12-18T09:00:00Z"
        )


def test_the_reviewer_is_told_to_mark_the_rounds_before():
    text = (ROOT / ".claude" / "agents" / "reviewer.md").read_text()
    assert "previous_findings" in text and '"rejected"' in text and '"reason"' in text


# --- HIR-1198: real send-back shapes, needs-Chandler, bug_hunter, cross-day repeats, HELD --


def test_hir1198_pr829_style_skips_checks_and_extracts_defect():
    body = (
        "**Review: sent back**\n\nDefects: one found.\n\n"
        '- **The "matching your filters" label is not fixed, though the PR says it is.** Details.\n\n'
        "  **Fix:** make the flag match the helper.\n\n"
        "Cases checked: empty, spaces.\n\n"
        "Checks:\n- Rules gate: ok.\n- Path stops: none.\n"
    )
    found = rr.findings_from_comment(body)
    assert [f["claim"] for f in found] == [
        'The "matching your filters" label is not fixed, though the PR says it is.'
    ]


def test_hir1198_pr827_style_ignores_detail_bullets():
    body = (
        "**Review: sent back**\n\nDefects: one found.\n\n"
        "**The first search after signing out is still not remembered.** Reproduced:\n\n"
        "- Input: signed in.\n- What happens: nothing stored.\n- Where: web/src/App.jsx.\n\n"
        "Fix (plain words): remember the page.\n\nCases checked: all.\n"
    )
    found = rr.findings_from_comment(body)
    assert [f["claim"] for f in found] == [
        "The first search after signing out is still not remembered."
    ]


def test_hir1198_bug_hunter_defect_header_with_italics_and_inline_fix():
    body = (
        "**Review: sent back** (bug hunt at 7b80b80)\n\n"
        "**Defect: a CV that says the owner is *learning* to deploy fills Yes.**\n\n"
        "- **Input:** Currently learning: deploying ML models.\n"
        "- **Where:** `web/src/cvProfile.js`.\n\n"
        "**Fix:** preserve the label's meaning.\n\n"
        "Checked and fine: drawer race test.\n\n"
        "Bug memory: none matched\n"
    )
    rec = rr.from_github(
        PR,
        FILES,
        [{"body": body, "created_at": "2026-12-18T20:24:36Z"}],
        "sent-back",
        "2026-12-18T20:24:36Z",
    )
    assert rec["role"] == "bug_hunter"
    assert [f["claim"] for f in rec["findings"]] == [
        "Defect: a CV that says the owner is *learning* to deploy fills Yes."
    ]


def test_hir1198_tests_run_line_does_not_hide_numbered_defects():
    body = (
        "**Review: sent back** (bug hunt at 80d18d4)\n\n"
        "Tests run: `uv run pytest -q` (415 passed).\n\n"
        "Two regressions remain:\n\n"
        '**1. Total pay "including bonus" is stored as base salary.**\n- Repro: €60,000.\n\n'
        "**2. Bonus before figure is stored when >= 20,000.**\n- Repro: $20,000.\n"
    )
    found = rr.findings_from_comment(body)
    assert len(found) == 2
    assert found[0]["claim"].startswith("1. Total pay")
    assert found[1]["claim"].startswith("2. Bonus before figure")


def test_hir1198_needs_chandler_keeps_findings_from_comment_or_last_send_back():
    hunt_sb = {
        "body": (
            "**Review: sent back** (bug hunt at abc)\n\n"
            "**The strip removes the holiday label.**\n\n**Fix:** keep the label.\n"
        ),
        "created_at": "2026-12-18T14:05:19Z",
    }
    rec = rr.from_github(PR, FILES, [hunt_sb], "needs-chandler", "2026-12-18T14:47:39Z")
    assert rec["verdict"] == "needs_chandler"
    assert rec["role"] == "bug_hunter"
    assert [f["claim"] for f in rec["findings"]] == ["The strip removes the holiday label."]


def test_hir1198_workflow_records_needs_chandler_comments():
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "review-runs.yml").read_text())
    cond = wf["jobs"]["record"]["if"]
    assert "'**Review: needs Chandler**'" in cond
    label_env = wf["jobs"]["record"]["steps"][1]["env"]["LABEL"]
    assert "'needs-chandler'" in label_env and "'**Review: needs Chandler**'" in label_env


def test_hir1198_cross_day_reviewer_repeats_stay_on_their_own_days():
    r1 = rr.from_reviewer(
        dict(REVIEWER_REPORT, ended_at="2026-12-17T10:00:00Z", started_at="2026-12-17T09:50:00Z"),
        PR,
        FILES,
        "2026-12-17T10:00:00Z",
    )
    r2 = rr.from_reviewer(
        dict(REVIEWER_REPORT, ended_at="2026-12-18T15:00:00Z", started_at="2026-12-18T14:50:00Z"),
        PR,
        FILES,
        "2026-12-18T15:00:00Z",
    )
    assert len(rr.for_day("2026-12-17", [r1, r2])) == 1
    assert len(rr.for_day("2026-12-18", [r1, r2])) == 1


def test_hir1198_held_verdict_is_accepted_with_no_label():
    rec = rr.from_reviewer(dict(REVIEWER_REPORT, verdict="HELD"), PR, FILES, "2026-12-17T20:10:00Z")
    assert rec["verdict"] == "held"
    assert rec["label"] is None
    assert "- Held: 1" in rr.summarize("2026-12-17", [rec])


def test_hir1198_bug_hunter_needs_chandler_role_and_stale_comment_guard():
    old_nc = {
        "body": "**Review: needs Chandler**\n\n**Old round 1 escalation.**\n",
        "created_at": "2026-12-18T10:00:00Z",
    }
    new_sb = {
        "body": "**Review: sent back** (bug hunt at def)\n\n**New round 2 defect.**\n",
        "created_at": "2026-12-18T11:00:00Z",
    }
    rec = rr.from_github(PR, FILES, [old_nc, new_sb], "needs-chandler", "2026-12-18T12:00:00Z")
    assert rec["round"] == 2
    assert rec["role"] == "bug_hunter"
    assert [f["claim"] for f in rec["findings"]] == ["New round 2 defect."]

    bh_nc = {
        "body": "**Review: needs Chandler** (bug hunt at aaa)\n\n### Defect: parser drops row.\n",
        "created_at": "2026-12-18T14:47:38Z",
    }
    rec2 = rr.from_github(PR, FILES, [bh_nc], "needs-chandler", "2026-12-18T14:47:38Z")
    assert rec2["role"] == "bug_hunter"
    assert [f["claim"] for f in rec2["findings"]] == ["Defect: parser drops row."]


def test_hir1198_duplicate_github_needs_chandler_records_collapse_to_one():
    label_rec = rr.make_record(
        pr=790,
        round=2,
        role="reviewer",
        verdict="needs_chandler",
        source="github",
        ended_at="2026-12-18T14:47:38Z",
        inputs_seen=rr.UNKNOWN_INPUTS,
        findings=[],
    )
    comment_rec = rr.make_record(
        pr=790,
        round=2,
        role="bug_hunter",
        verdict="needs_chandler",
        source="github",
        ended_at="2026-12-18T14:47:39Z",
        inputs_seen=rr.UNKNOWN_INPUTS,
        findings=[{"claim": "real bug"}],
    )
    kept = rr.for_day("2026-12-18", [label_rec, comment_rec])
    assert len(kept) == 1
    assert kept[0]["role"] == "bug_hunter"
    assert [f["claim"] for f in kept[0]["findings"]] == ["real bug"]


def test_hir1198_for_day_keeps_unpaired_github_and_pairs_nearest_preceding():
    g_d1 = rr.from_github(PR, FILES, [], "review-passed", "2026-12-17T10:00:00Z")
    r_d2 = rr.from_reviewer(
        dict(
            REVIEWER_REPORT,
            verdict="MERGING",
            ended_at="2026-12-18T15:00:00Z",
            started_at="2026-12-18T14:50:00Z",
        ),
        PR,
        FILES,
        "2026-12-18T15:00:00Z",
    )
    assert len(rr.for_day("2026-12-17", [g_d1, r_d2])) == 1
    assert len(rr.for_day("2026-12-18", [g_d1, r_d2])) == 1

    g1 = rr.from_github(PR, FILES, [], "review-passed", "2026-12-17T23:55:00Z")
    r1 = rr.from_reviewer(
        dict(
            REVIEWER_REPORT,
            verdict="MERGING",
            ended_at="2026-12-18T00:05:00Z",
            started_at="2026-12-18T00:00:00Z",
        ),
        PR,
        FILES,
        "2026-12-18T00:05:00Z",
    )
    g2 = rr.from_github(PR, FILES, [], "review-passed", "2026-12-18T14:00:00Z")
    r2 = rr.from_reviewer(
        dict(
            REVIEWER_REPORT,
            verdict="MERGING",
            ended_at="2026-12-18T14:01:00Z",
            started_at="2026-12-18T13:55:00Z",
        ),
        PR,
        FILES,
        "2026-12-18T14:01:00Z",
    )
    assert [r["ended_at"] for r in rr.for_day("2026-12-17", [g1, r1, g2, r2])] == [
        "2026-12-18T00:05:00Z"
    ]
    assert [r["ended_at"] for r in rr.for_day("2026-12-18", [g1, r1, g2, r2])] == [
        "2026-12-18T14:01:00Z"
    ]


def test_hir1198_findings_parser_handles_md_headings_fix_lists_and_edge_shapes():
    per_defect_fix = (
        "**Review: sent back**\n\n"
        "**Defect 1: alpha fails.**\n\n**Fix:**\n- do A\n- do B\n\n"
        "---\n\n"
        "**Defect 2: beta breaks.**\n\n**Fix:**\n- do C\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(per_defect_fix)] == [
        "Defect 1: alpha fails.",
        "Defect 2: beta breaks.",
    ]

    md_headings = (
        "**Review: sent back** (bug hunt at abc)\n\n"
        "### Defect: hidden tag leaks text\n- **Input (CV text):** x\n- **Why it is new:** y\n"
        "### 2. Second problem\n- **Repro 1:** z\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(md_headings)] == [
        "Defect: hidden tag leaks text",
        "2. Second problem",
    ]

    label_only = "**Review: sent back**\n\n**Defect:** foo breaks on empty input.\n"
    assert [f["claim"] for f in rr.findings_from_comment(label_only)] == [
        "Defect: foo breaks on empty input."
    ]

    punct_after = "**Review: sent back**\n\n**Defect: foo fails**: details.\n"
    assert [f["claim"] for f in rr.findings_from_comment(punct_after)] == ["Defect: foo fails"]

    inline_defects = "**Review: sent back**\n\nDefects: **the login button fails.**\n"
    assert [f["claim"] for f in rr.findings_from_comment(inline_defects)] == [
        "the login button fails."
    ]

    tests_bullets = "**Bug hunt: none found**\n\nTests run:\n- `pytest` passed\n- `ruff` passed\n"
    assert rr.findings_from_comment(tests_bullets) == []

    nested_fixes = (
        "**Review: sent back**\n\nFixes:\n"
        "1. Fix outer bug.\n  - sub detail A\n  - sub detail B\n"
        "2. Add test.\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(nested_fixes)] == [
        "Fix outer bug.",
        "Add test.",
    ]

    unnumbered_md = (
        "**Review: sent back** (bug hunt at b93f)\n\n"
        "### A repeat that has not been run counts as zero\n"
        "- **Input:** empty folder\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(unnumbered_md)] == [
        "A repeat that has not been run counts as zero"
    ]

    summary_heading = (
        "**Review: sent back** (bug hunt at 1234)\n\n"
        "### Summary table drops the last row\n"
        "- **Input:** 3 rows\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(summary_heading)] == [
        "Summary table drops the last row"
    ]

    bold_defects_label = "**Review: sent back**\n\n**Defects:** **the login button fails.**\n"
    assert [f["claim"] for f in rr.findings_from_comment(bold_defects_label)] == [
        "the login button fails."
    ]

    tests_blank_line = "**Bug hunt: none found**\n\n**Tests run:**\n\n- `pytest` passed\n"
    assert rr.findings_from_comment(tests_blank_line) == []

    mixed_headings = (
        "**Review: sent back** (bug hunt at 1234)\n\n"
        "### 1. First defect\n- **Input:** a\n"
        "### Second unnumbered defect\n- **Input:** b\n"
        "### 2. Fix required\n- do x\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(mixed_headings)] == [
        "1. First defect",
        "Second unnumbered defect",
    ]


def test_hir1198_r2_dedup_prefers_later_comment_and_pairing_prefers_preceding():
    # Label fallback (bug_hunter stale sent[-1]) fires 1s before reviewer needs-chandler comment
    stale_label = rr.make_record(
        pr=790,
        round=2,
        role="bug_hunter",
        verdict="needs_chandler",
        source="github",
        ended_at="2026-12-18T14:47:38Z",
        inputs_seen=rr.UNKNOWN_INPUTS,
        findings=[{"claim": "stale"}],
    )
    fresh_comment = rr.make_record(
        pr=790,
        round=2,
        role="reviewer",
        verdict="needs_chandler",
        source="github",
        ended_at="2026-12-18T14:47:39Z",
        inputs_seen=rr.UNKNOWN_INPUTS,
        findings=[],
    )
    kept = rr.for_day("2026-12-18", [stale_label, fresh_comment])
    assert len(kept) == 1
    assert kept[0]["role"] == "reviewer" and kept[0]["findings"] == []

    # Preceding github record beats closer future github record
    g1 = rr.from_github(PR, FILES, [], "review-passed", "2026-12-17T23:55:00Z")
    r1 = rr.from_reviewer(
        dict(
            REVIEWER_REPORT,
            verdict="MERGING",
            ended_at="2026-12-18T00:05:00Z",
            started_at="2026-12-18T00:00:00Z",
        ),
        PR,
        FILES,
        "2026-12-18T00:05:00Z",
    )
    g2 = rr.from_github(PR, FILES, [], "review-passed", "2026-12-18T00:06:00Z")
    r2 = rr.from_reviewer(
        dict(
            REVIEWER_REPORT,
            verdict="MERGING",
            ended_at="2026-12-18T00:07:00Z",
            started_at="2026-12-18T00:02:00Z",
        ),
        PR,
        FILES,
        "2026-12-18T00:07:00Z",
    )
    assert [r["ended_at"] for r in rr.for_day("2026-12-17", [g1, r1, g2, r2])] == [
        "2026-12-18T00:05:00Z"
    ]
    assert [r["ended_at"] for r in rr.for_day("2026-12-18", [g1, r1, g2, r2])] == [
        "2026-12-18T00:07:00Z"
    ]


def test_hir1198_r3_two_pass_pairing_and_parser_regressions():
    # Earlier unpaired reviewer must not steal a future github record from its delta>=0 owner
    r_orphan = rr.from_reviewer(
        dict(REVIEWER_REPORT, ended_at="2026-12-17T23:56:00Z", started_at="2026-12-17T23:50:00Z"),
        PR,
        FILES,
        "2026-12-17T23:56:00Z",
    )
    g_owner = rr.from_github(
        PR, FILES, [sent_back_comment("2026-12-17T23:59:00Z")], "sent-back", "2026-12-17T23:59:00Z"
    )
    r_owner = rr.from_reviewer(
        dict(REVIEWER_REPORT, ended_at="2026-12-18T00:00:30Z", started_at="2026-12-17T23:59:10Z"),
        PR,
        FILES,
        "2026-12-18T00:00:30Z",
    )
    dec17 = rr.for_day("2026-12-17", [r_orphan, g_owner, r_owner])
    dec18 = rr.for_day("2026-12-18", [r_orphan, g_owner, r_owner])
    assert sorted(r["ended_at"] for r in dec17) == [
        "2026-12-17T23:56:00Z",
        "2026-12-18T00:00:30Z",
    ]
    assert dec18 == []

    # Inline Tests run followed by blank line must not swallow later defect list
    after_inline = (
        "**Review: sent back**\n\n"
        "Tests run: `pytest` (83 passed)\n\n"
        "- **Defect: row dropped on empty input.**\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(after_inline)] == [
        "Defect: row dropped on empty input."
    ]

    after_header_list = (
        "**Review: sent back**\n\n"
        "**Tests run:**\n- `pytest` passed\n\n"
        "- **Defect: stale cache after reset.**\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(after_header_list)] == [
        "Defect: stale cache after reset."
    ]

    # Standalone Summary heading stops findings; Summary-prefixed defect still extracts
    standalone_summary = "**Review: sent back**\n\n### Summary\n- all checked\n"
    assert rr.findings_from_comment(standalone_summary) == []
    bold_summary = "**Review: sent back**\n\n**Summary:**\n- all checked\n"
    assert rr.findings_from_comment(bold_summary) == []

    # Numbered headings whose title starts with Fix or Checks are real defects
    numbered_titles = (
        "**Review: sent back**\n\n"
        "### 1. Fix button stays disabled\n- **Input:** click\n"
        "### 2. Checks fail on empty input\n- **Input:** []\n"
    )
    assert [f["claim"] for f in rr.findings_from_comment(numbered_titles)] == [
        "1. Fix button stays disabled",
        "2. Checks fail on empty input",
    ]
