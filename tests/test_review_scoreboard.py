"""The weekly review scoreboard (HIR-1042). Pure functions on made-up records; no model,
no network, no Linear."""

import os
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import review_scoreboard as sb  # noqa: E402

TODAY = date(2026, 12, 18)


def change(pr, merged, lines=None, ticket=None, sha=None):
    return {
        "pr": pr,
        "sha": sha or f"s{pr}",
        "merged": merged,
        "ticket": ticket,
        "lines": lines or {"site and data code": 100},
    }


def bug(bid, pr, files=("app/fit.py",)):
    return {"id": bid, "pr": pr, "files": list(files), "path": f"{bid}.md"}


# --- reading ------------------------------------------------------------------------------


def test_the_log_counts_merges_and_squashes_and_leaves_out_tests_and_notes():
    log = "\n".join(
        [
            "@@aaa\x00Merge pull request #12 from o/chandlershortlidge/hir-77-thing\x00"
            "2026-12-15T10:00:00+00:00",
            "",
            "10\t2\tapp/fit.py",
            "5\t5\ttests/test_fit.py",
            "3\t0\tREADME.md",
            "4\t1\tweb/src/{Old.tsx => New.tsx}",
            "-\t-\tweb/logo.png",
            "@@bbb\x00HIR-80: tidy the poll (#13)\x002026-12-14T10:00:00+00:00",
            "7\t0\tscripts/poll.py",
            "@@ccc\x00Start the repository\x002026-12-13T10:00:00+00:00",
            "9\t0\tapp/x.py",
        ]
    )
    out = sb.parse_log(log)
    assert [c["pr"] for c in out] == [12, 13]
    assert out[0]["ticket"] == "HIR-77" and out[1]["ticket"] == "HIR-80"
    assert dict(out[0]["lines"]) == {"site and data code": 12, "web page": 5}
    assert dict(out[1]["lines"]) == {"automation": 7}


def test_only_bugs_linked_to_the_change_that_introduced_them_count(tmp_path):
    cases = tmp_path / "bug-memory" / "cases"
    drafts = tmp_path / "bug-memory" / "drafts"
    cases.mkdir(parents=True)
    drafts.mkdir()
    (cases / "a.md").write_text(
        '---\nid: HIR-1\nintroduced_in: "#12"\nfiles: [app/fit.py, web/a.tsx]\n---\n# x\n'
    )
    (drafts / "b.md").write_text("---\nid: HIR-2\nintroduced_in: to complete\nfiles: []\n---\n")
    (drafts / "README.md").write_text("# Drafts\n")
    bugs = sb.read_bugs(tmp_path)
    assert [(b["id"], b["pr"], b["files"]) for b in bugs] == [
        ("HIR-1", 12, ["app/fit.py", "web/a.tsx"])
    ]
    assert sb.bug_area(bugs[0]) == "site and data code"


def test_the_version_in_force_is_the_last_edit_before_the_change():
    # first-parent positions: 0 is newest. Edits at 2 and 5.
    tl = [(2, "v2"), (5, "v1")]
    assert sb.version_at(1, tl) == "v2"
    assert sb.version_at(2, tl) == "v1"  # an edit in the change itself was not yet in force
    assert sb.version_at(6, tl, "none") == "none"


# --- the numbers --------------------------------------------------------------------------


def test_young_weeks_are_marked_provisional_and_old_ones_are_not():
    changes = [change(1, "2026-12-15T10:00:00+00:00"), change(2, "2026-10-13T10:00:00+00:00")]
    linear = {"HIR-9": {"created": "2026-10-20T00:00:00Z"}}
    text = sb.cohort_table(changes, [bug("HIR-9", 2)], linear, TODAY)
    rows = text.splitlines()
    assert rows[2].startswith("| 14 Dec 2026") and rows[2].count("provisional") == 2
    assert (
        rows[3] == "| 12 Oct 2026 | 1 | 1 (100.0 per 100) | 1 (100.0 per 100) | 1 (100.0 per 100) |"
    )


def test_a_bug_found_after_the_window_counts_only_so_far():
    changes = [change(2, "2026-10-13T10:00:00+00:00")]
    linear = {"HIR-9": {"created": "2026-11-30T00:00:00Z"}}  # 47 days after merge
    row = sb.cohort_table(changes, [bug("HIR-9", 2)], linear, TODAY).splitlines()[2]
    assert row == "| 12 Oct 2026 | 1 | 0 (0.0 per 100) | 1 (100.0 per 100) | 1 (100.0 per 100) |"


def test_a_bug_with_no_found_date_says_so_rather_than_zero():
    changes = [change(2, "2026-10-13T10:00:00+00:00")]
    text = sb.cohort_table(changes, [bug("HIR-9", 2)], {}, TODAY)
    assert "cannot tell: 1 bug(s) with no found date" in text.splitlines()[2]
    assert "0 (0.0 per 100)" not in text.splitlines()[2]
    assert "1 bug(s) have no found date" in text


def test_lines_per_area_count_the_bug_in_its_own_area():
    changes = [change(1, "2026-12-01T00:00:00+00:00", {"web page": 2000, "automation": 500})]
    text = sb.area_table(changes, [bug("HIR-9", 1, ["web/src/App.tsx"])], TODAY, lambda c: "v1")
    assert "| v1 (provisional) | web page | 2000 | 1 | 0.5 |" in text
    assert "| v1 (provisional) | automation | 500 | 0 | 0.0 |" in text


def test_kind_comes_from_the_ticket_label():
    linear = {"HIR-1": {"labels": ["autopilot", "Bug"]}, "HIR-2": {"labels": ["Feature"]}}
    assert sb.kind_of("HIR-1", linear) == "bug fix"
    assert sb.kind_of("HIR-2", linear) == "feature"
    assert sb.kind_of("HIR-3", linear) == "not known"
    assert sb.kind_of(None, linear) == "no ticket"


def test_findings_accepted_cannot_be_computed_while_no_outcome_is_recorded():
    recs = [{"pr": 1, "round": 1, "role": "reviewer", "verdict": "sent_back", "source": "github",
             "findings": [{"claim": "x", "outcome": None}]}]  # fmt: skip
    text = sb.findings_section(recs)
    assert "Cannot be computed yet" in text and "%" not in text
    assert sb.findings_section([]) == "Cannot be computed yet: there are no review records."


def test_findings_accepted_are_split_by_version_and_the_reviewers_own_record_wins():
    base = {"pr": 1, "round": 1, "role": "reviewer", "verdict": "sent_back"}
    recs = [
        base | {"source": "github", "findings": [{"claim": "a"}, {"claim": "b"}]},
        base
        | {
            "source": "reviewer",
            "prompt_version": "abc",
            "findings": [
                {"claim": "a", "outcome": "accepted"},
                {"claim": "b", "outcome": "rejected"},
            ],
        },
    ]
    text = sb.findings_section(recs)
    assert "1 review records, 2 findings." in text
    assert "| abc | not recorded | 2 | 2 | 1 | 50% |" in text


def test_the_live_gap_compares_the_same_bugs():
    cases = [
        {"pr": 10, "kind": "bug", "bugs": [{"ticket": "HIR-1"}, {"ticket": "HIR-2"}]},
        {"pr": 11, "kind": "control", "bugs": []},
    ]
    live = {10: {"verdict": "PASS", "caught": False}}
    run = {"bugs": {"HIR-1": "caught", "HIR-2": "passed"}, "controls": {}}
    text = sb.gap_section(cases, live, [("plan", "v9", run)])
    assert "| plan | v9 | 2 | 0 | 1 | +50 points |" in text
    assert sb.gap_section([], {}, []).startswith("Cannot be computed yet")


def test_the_comment_links_its_records_and_lists_what_it_waits_on():
    changes = [change(1, "2026-12-15T10:00:00+00:00", ticket="HIR-5")]
    text = sb.render("o/r", "f" * 40, TODAY, changes, [], {}, [], "GAP", lambda c: "v1 / not read")
    for link in (
        "tree/review-runs/runs",
        "bug-memory/cases",
        "scripts/review_eval",
        "commits/main",
    ):
        assert link in text
    assert "**Waiting on**: bugs linked to the change that introduced them" in text
    assert "Cannot be computed on this run: the labels of only 0 of the 1" in text
    assert "GAP" in text


def test_ticket_facts_are_read_from_linear_in_batches_of_a_hundred():
    sent = []

    def post(payload):
        sent.append(payload["variables"]["n"])
        return {"data": {"issues": {"nodes": [
            {"identifier": f"HIR-{n:g}", "createdAt": "2026-12-01T00:00:00Z",
             "labels": {"nodes": [{"name": "Bug"}]}} for n in payload["variables"]["n"]
        ]}}}  # fmt: skip

    out = sb.linear_info("key", [f"HIR-{n}" for n in range(1, 151)], post=post)
    assert [len(b) for b in sent] == [100, 50]
    assert out["HIR-150"] == {"created": "2026-12-01T00:00:00Z", "labels": ["Bug"]}


# --- one age rule (HIR-1204) --------------------------------------------------------------


def test_a_monday_run_over_the_default_weeks_has_a_final_sixty_day_week():
    for today in (date(2026, 12, 21), date(2026, 12, 28), date(2027, 3, 1)):
        assert today.weekday() == 0
        oldest = today - sb.timedelta(weeks=sb.WEEKS - 1)
        assert sb.judged(oldest, today, 60)
        changes = [change(1, f"{oldest.isoformat()}T10:00:00+00:00")]
        row = sb.cohort_table(changes, [], {}, today).splitlines()[2]
        assert "provisional" not in row
    assert not sb.judged(date(2026, 10, 26), date(2026, 12, 21), 60)  # 10 weeks: 57 days


def test_every_table_counts_a_weeks_age_from_its_last_day():
    # Week of Mon 26 Oct 2026 ends Sun 1 Nov; on 28 Dec that is 57 days, under 60,
    # although the Monday is 63 days old.
    today = date(2026, 12, 28)
    changes = [change(1, "2026-10-26T10:00:00+00:00")]
    cohort = sb.cohort_table(changes, [], {}, today).splitlines()[2]
    assert "provisional" in cohort.split("|")[4]
    split = sb.split_table(changes, [], lambda c: "v1", "Version", today)
    assert "v1 (provisional)" in split


# --- split by version (HIR-1204) ----------------------------------------------------------


def test_area_and_kind_are_split_by_the_version_in_force():
    today = date(2027, 3, 1)
    changes = [
        change(1, "2026-12-15T10:00:00+00:00", {"web page": 1000}, ticket="HIR-1", sha="new"),
        change(2, "2026-11-02T10:00:00+00:00", {"web page": 500}, ticket="HIR-2", sha="old"),
    ]
    bugs = [bug("HIR-9", 2, ["web/src/App.tsx"])]
    version = {"new": "v2", "old": "v1"}
    of = lambda c: version[c["sha"]]  # noqa: E731

    area = sb.area_table(changes, bugs, today, of).splitlines()
    assert area[2:] == ["| v2 | web page | 1000 | 0 | 0.0 |", "| v1 | web page | 500 | 1 | 2.0 |"]

    linear = {"HIR-1": {"labels": ["Bug"]}, "HIR-2": {"labels": ["Bug"]}}
    kind = sb.split_table(changes, bugs, lambda c: sb.kind_of(c["ticket"], linear), "Kind",
                          today, of).splitlines()  # fmt: skip
    assert kind[0].startswith("| Reviewer instructions / bug memory | Kind | Changes")
    assert kind[2:] == [
        "| v2 | bug fix | 1 | 1000 | 0 | 0.0 | 0.0 |",
        "| v1 | bug fix | 1 | 500 | 1 | 100.0 | 2.0 |",
    ]


def test_a_change_merged_early_on_the_oldest_monday_is_counted(tmp_path, monkeypatch, capsys):
    # Git reads a bare --since date at the current time of day: a merge at 05:00 UTC on the
    # oldest Monday must still count, whenever the script runs.
    def commit(subject, when):
        env = os.environ | {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
        subprocess.run(
            ["git", "-C", str(tmp_path), "commit", "-q", "--allow-empty", "-m", subject],
            env=env,
            check=True,
        )

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for k, v in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
        subprocess.run(["git", "-C", str(tmp_path), "config", k, v], check=True)
    commit("Start", "2026-10-01T10:00:00+00:00")
    commit("Early Monday change (#501)", "2026-10-12T05:00:00+00:00")
    commit("Later Monday change (#502)", "2026-10-12T23:00:00+00:00")
    commit("A Sunday before the window (#500)", "2026-10-11T23:30:00+00:00")
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    monkeypatch.setattr(sb, "replay_runs", lambda: ([], {}, []))
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    assert sb.main(["--print", "--today", "2026-12-21", "--ref", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert "| 12 Oct 2026 | 2 |" in out
    assert "2 merged changes since 2026-10-12" in out


# --- marks from earlier rounds (HIR-1158) -------------------------------------------------


def test_a_second_rounds_marks_give_the_first_rounds_findings_a_share():
    """HIR-1158: records are never edited, so round 2 marks round 1's findings."""
    first = {
        "pr": 7,
        "round": 1,
        "role": "reviewer",
        "verdict": "sent_back",
        "source": "reviewer",
        "prompt_version": "v1",
        "playbook_version": "m1",
        "findings": [{"claim": "Fix `a`."}, {"claim": "Fix b."}, {"claim": "Fix c."}],
    }
    second = first | {
        "round": 2,
        "verdict": "pass",
        "prompt_version": "v2",
        "findings": [],
        "previous_findings": [
            {"round": 1, "claim": "fix a.", "outcome": "accepted"},
            {"round": 1, "claim": "Fix b.", "outcome": "rejected", "reason": "not needed"},
        ],
    }
    text = sb.findings_section([first, second])
    assert "2 review records, 3 findings." in text
    # judged under the version that made the finding, not the one that marked it
    assert "| v1 | m1 | 3 | 2 | 1 | 50% |" in text
    assert "| v2 | m1 | 0 | 0 | 0 |" in text


def test_a_mark_whose_finding_has_no_record_still_counts():
    second = {
        "pr": 8,
        "round": 2,
        "role": "reviewer",
        "verdict": "pass",
        "source": "reviewer",
        "prompt_version": "v2",
        "findings": [],
        "previous_findings": [{"round": 1, "claim": "Fix a.", "outcome": "fixed"}],
    }
    text = sb.findings_section([second])
    assert "| not recorded | not recorded | 1 | 1 | 1 | 100% |" in text


# --- tickets still owing a live step after merge (HIR-1238) -------------------------------


def test_live_steps_owed_covers_zero_recent_and_old_and_excludes_closed():
    today = date(2026, 12, 21)

    # Zero open tickets: completed and canceled tickets still carrying the label are excluded.
    closed_only = {
        "HIR-1": {
            "labels": ["live-step-owed"],
            "state": {"name": "Done", "type": "completed"},
            "owed_since": "2026-12-01T10:00:00Z",
        },
        "HIR-2": {
            "labels": ["live-step-owed"],
            "state": {"name": "Canceled", "type": "canceled"},
            "owed_since": "2026-12-01T10:00:00Z",
        },
        "HIR-3": {
            "labels": ["Bug"],
            "state": {"name": "In Progress", "type": "started"},
            "owed_since": "2026-12-01T10:00:00Z",
        },
    }
    assert sb.live_steps_owed(closed_only, today) == ([], [])
    assert sb.live_steps_line(closed_only, today) == (
        "0 open tickets carry `live-step-owed`, 0 older than 3 days."
    )

    # Some recent open tickets (<= 3 days, including exact 3-day boundary).
    recent_only = {
        "HIR-541": {
            "labels": ["live-step-owed"],
            "state": {"name": "In Progress", "type": "started"},
            "createdAt": "2026-12-01T10:00:00Z",  # created 20 days ago, but label added 1 day ago
            "history": {
                "nodes": [
                    {
                        "createdAt": "2026-12-20T12:00:00Z",
                        "addedLabels": [{"name": "live-step-owed"}],
                    },
                    {
                        "createdAt": "2026-12-05T12:00:00Z",
                        "addedLabels": [{"name": "Bug"}],
                    },
                ]
            },
        },
        "HIR-600": {
            "labels": ["live-step-owed"],
            "state": {"name": "In Progress", "type": "started"},
            "owed_since": "2026-12-18T00:00:00Z",  # exactly 3 days old -> not older than 3 days
        },
    }
    assert sb.live_steps_owed(recent_only, today) == (["HIR-541", "HIR-600"], [])
    assert sb.live_steps_line(recent_only, today) == (
        "2 open tickets carry `live-step-owed`, 0 older than 3 days."
    )

    # Mix of recent, old (> 3 days, including one not in recent `changes`), and closed tickets.
    mixed = {
        "HIR-10": {
            "labels": ["Bug", "live-step-owed"],
            "state": {"name": "In Progress", "type": "started"},
            "owed_since": "2026-12-17T23:59:59Z",  # 4 days old
        },
        "HIR-2": {
            "labels": ["live-step-owed"],
            "state": {"name": "Todo", "type": "unstarted"},
            "history": [
                {"createdAt": "2026-12-10T09:00:00Z", "addedLabels": [{"name": "live-step-owed"}]},
                {"createdAt": "2026-12-15T09:00:00Z", "addedLabels": [{"name": "live-step-owed"}]},
            ],  # re-added 6 days ago -> still > 3 days old
        },
        "HIR-99": {
            "labels": ["live-step-owed"],
            "state": {"name": "In Progress", "type": "started"},
            "owed_since": "2026-12-20T08:00:00Z",  # 1 day old
        },
        "HIR-5": {
            "labels": ["live-step-owed"],
            "state": "completed",
            "owed_since": "2026-12-01T00:00:00Z",
        },
    }
    assert sb.live_steps_owed(mixed, today) == (["HIR-2", "HIR-10", "HIR-99"], ["HIR-2", "HIR-10"])
    assert sb.live_steps_line(mixed, today) == (
        "3 open tickets carry `live-step-owed`, 2 older than 3 days: HIR-2, HIR-10."
    )


def test_live_steps_owed_falls_back_to_merge_updated_or_created_timestamps():
    today = date(2026, 12, 21)
    changes = [change(1, "2026-12-16T10:00:00+00:00", ticket="HIR-20")]
    issues = {
        "HIR-20": {
            "labels": ["live-step-owed"],
            "state": {"type": "started"},
            "createdAt": "2026-12-20T00:00:00Z",  # merge timestamp (5 days ago) takes precedence
        },
        "HIR-21": {
            "labels": ["live-step-owed"],
            "state": {"type": "started"},
            "updatedAt": "2026-12-15T00:00:00Z",  # 6 days old
        },
        "HIR-22": {
            "labels": ["live-step-owed"],
            "state": {"type": "started"},
            "created": "2026-12-19T00:00:00Z",  # 2 days old
        },
    }
    assert sb.live_steps_owed(issues, today, changes) == (
        ["HIR-20", "HIR-21", "HIR-22"],
        ["HIR-20", "HIR-21"],
    )


def test_live_steps_line_handles_singular_and_missing_linear():
    today = date(2026, 12, 21)
    assert sb.live_steps_line(None, today) == (
        "cannot be computed on this run (it needs the Linear key)."
    )
    one_old = {
        "HIR-7": {
            "labels": ["live-step-owed"],
            "state": {"type": "started"},
            "owed_since": "2026-12-10T00:00:00Z",
        }
    }
    assert sb.live_steps_line(one_old, today) == (
        "1 open ticket carries `live-step-owed`, 1 older than 3 days: HIR-7."
    )


def test_live_step_issues_queries_open_issues_and_paginates():
    calls = []

    def post(payload):
        calls.append(payload)
        after = payload["variables"]["after"]
        if after is None:
            return {
                "data": {
                    "issues": {
                        "pageInfo": {"hasNextPage": True, "endCursor": "c1"},
                        "nodes": [
                            {
                                "identifier": "HIR-541",
                                "createdAt": "2026-12-01T00:00:00Z",
                                "updatedAt": "2026-12-20T00:00:00Z",
                                "state": {"name": "In Progress", "type": "started"},
                                "labels": {"nodes": [{"name": "live-step-owed"}]},
                                "history": {
                                    "nodes": [
                                        {
                                            "createdAt": "2026-12-20T12:00:00Z",
                                            "addedLabels": [{"name": "live-step-owed"}],
                                        }
                                    ]
                                },
                            }
                        ],
                    }
                }
            }
        return {
            "data": {
                "issues": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [
                        {
                            "identifier": "HIR-12",
                            "createdAt": "2026-12-10T00:00:00Z",
                            "updatedAt": "2026-12-12T00:00:00Z",
                            "state": {"name": "Todo", "type": "unstarted"},
                            "labels": {"nodes": [{"name": "live-step-owed"}]},
                            "history": {"nodes": []},
                        }
                    ],
                }
            }
        }

    out = sb.live_step_issues("key", post=post)
    assert len(calls) == 2
    q = calls[0]["query"]
    assert 'nin: ["completed", "canceled"]' in q
    assert "issues(first: 20," in q
    assert "labels(first: 20)" in q
    assert "history(first: 50)" in q
    assert calls[0]["variables"]["label"] == "live-step-owed"
    assert out["HIR-541"]["owed_since"] == "2026-12-20T12:00:00Z"
    assert out["HIR-12"]["owed_since"] is None
    assert out["HIR-12"]["updated"] == "2026-12-12T00:00:00Z"


def test_render_shows_one_live_steps_owed_line():
    today = date(2026, 12, 21)
    changes = [
        change(1, "2026-12-15T10:00:00+00:00", ticket="HIR-964"),
        change(2, "2026-12-14T10:00:00+00:00", ticket="HIR-800"),
    ]
    linear = {
        "HIR-964": {"labels": ["Bug"]},
        "HIR-800": {"labels": ["Feature"]},
    }
    live_owed = {
        "HIR-964": {
            "labels": ["Bug", "live-step-owed"],
            "state": {"type": "started"},
            "owed_since": "2026-12-15T10:00:00Z",  # 6 days old
        },
        "HIR-1010": {
            "labels": ["live-step-owed"],
            "state": {"type": "started"},
            "owed_since": "2026-12-20T10:00:00Z",  # 1 day old
        },
        "HIR-500": {
            "labels": ["live-step-owed"],
            "state": {"type": "completed"},
            "owed_since": "2026-12-01T10:00:00Z",  # closed -> excluded
        },
    }
    text = sb.render(
        "o/r",
        "f" * 40,
        today,
        changes,
        [],
        linear,
        [],
        "GAP",
        lambda c: "v1",
        live_owed=live_owed,
    )
    owed_lines = [line for line in text.splitlines() if "live-step-owed" in line]
    assert owed_lines == [
        "**Live steps owed**: 2 open tickets carry `live-step-owed`, 1 older than 3 days: HIR-964."
    ]
