"""The bug hunter is pointed at the past bugs that match a change, and only those (HIR-1041)."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("bug_memory", ROOT / "scripts" / "bug_memory.py")
bm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bm)

CASES = bm.load_cases()


def ids(found):
    return [c["id"] for c in found["cases"]]


def test_all_18_cases_are_read():
    assert len(CASES) >= 18


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_a_change_to_a_cases_files_opens_that_case(case):
    assert case["id"] in ids(bm.match(case["files"]))


def test_three_past_changes_open_their_own_case():
    """The files the real pull requests changed (git diff of #167, #310, #460)."""
    assert "HIR-293" in ids(bm.match(["scripts/merge_reviewed.py", "tests/test_merge_reviewed.py"]))
    assert "HIR-615" in ids(
        bm.match(
            [
                "app/invariants.py",
                "docs/invariants.md",
                "tests/test_invariants.py",
                "tests/test_state_machines.py",
            ]
        )
    )
    assert "HIR-786" in ids(
        bm.match(
            [
                "app/queries.py",
                "tests/test_queries.py",
                "web/src/JobList.jsx",
                "web/src/filterChips.js",
                "web/src/filterChips.test.jsx",
                "web/src/queryFilters.test.jsx",
            ]
        )
    )


def test_a_shared_file_ranks_above_a_shared_area():
    found = bm.match(["web/src/ProfileDrawer.jsx"])
    assert ids(found)[0] == "HIR-717"
    assert found["cases"][0]["why"] == "same file web/src/ProfileDrawer.jsx"
    assert all(c["why"] == "same area (web-ui)" for c in found["cases"][1:])


def test_a_change_matching_no_case_names_nothing():
    found = bm.match(["README.md", "app/geo.py", "tests/test_geo.py"])
    assert found == {"cases": [], "sections": []}
    assert bm.bundle(["README.md", "app/geo.py"]) == ""
    assert bm.render(found).startswith("No past bug matches this change")


def test_at_most_three_cases_however_many_match():
    every_file = sorted({f for c in CASES for f in c["files"]})
    assert len(bm.match(every_file)["cases"]) == bm.MAX_CASES == 3


def test_excluded_cases_are_hidden_from_the_match_and_the_index():
    files = ["web/src/JobList.jsx"]
    hidden = {"HIR-625", "HIR-628"}
    assert not hidden & set(ids(bm.match(files, hidden)))
    text = bm.bundle(files, hidden)
    assert text and "| HIR-625 |" not in text and "| HIR-628 |" not in text
    assert "| HIR-783 |" in text


def test_playbook_sections_for_the_area_and_the_cases_category(tmp_path):
    mem = tmp_path / "bug-memory"
    (mem / "cases").mkdir(parents=True)
    (mem / "playbook" / "by-area").mkdir(parents=True)
    (mem / "playbook" / "by-category").mkdir(parents=True)
    (mem / "INDEX.md").write_text("| Case |\n| HIR-1 |\n")
    (mem / "cases" / "2026-12-01-hir-1-x.md").write_text(
        "---\nid: HIR-1\narea: search\ncategory: function-not-registered-on-all-paths\n"
        "files: [app/queries.py]\n---\n# HIR-1\n"
    )
    (mem / "playbook" / "by-area" / "search.md").write_text("search lessons\n")
    (mem / "playbook" / "by-category" / "function-not-registered-on-all-paths.md").write_text(
        "registration lessons\n"
    )
    (mem / "playbook" / "by-area" / "web-ui.md").write_text("not this one\n")
    found = bm.match(["app/queries.py"], memory=mem)
    assert ids(found) == ["HIR-1"]
    assert [p.name for p in found["sections"]] == [
        "search.md",
        "function-not-registered-on-all-paths.md",
    ]
    text = bm.bundle(["app/queries.py"], memory=mem)
    assert "search lessons" in text and "registration lessons" in text
    assert "not this one" not in text


def test_every_area_a_case_uses_can_be_reached_from_a_path():
    assert {c["area"] for c in CASES} <= {area for _, area in bm.AREAS}


def test_the_command_prints_what_to_open(capsys):
    assert bm.main(["match", "--files", "app/queries.py"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Read: bug-memory/INDEX.md\n")
    assert "Open: bug-memory/cases/2026-12-10-hir-786-sql-function-registered-on-one-path.md" in out


def test_a_rule_written_from_a_hidden_case_keeps_its_signal_but_not_the_id(tmp_path):
    """HIR-1237: the replay hides the change's own case, and the rule written from that
    case still reaches it, but without the case's id (any case) in its text."""
    mem = tmp_path / "bug-memory"
    (mem / "cases").mkdir(parents=True)
    (mem / "playbook" / "by-category").mkdir(parents=True)
    (mem / "INDEX.md").write_text("| Case |\n| HIR-1 |\n| HIR-12 |\n")
    for cid in ("HIR-1", "HIR-12"):
        (mem / "cases" / f"2026-12-01-{cid.lower()}-x.md").write_text(
            f"---\nid: {cid}\narea: search\ncategory: slow\nfiles: [app/queries.py]\n---\n# {cid}\n"
        )
    (mem / "playbook" / "by-category" / "slow.md").write_text(
        "---\ncategory: slow\ncases: [HIR-1, HIR-12]\nareas: [search]\nfiles: [app/queries.py]\n"
        "---\n## Signals\n- HIR-1: a loop runs a query per row (see hir-1-x.md)\n"
        "- HIR-12: the cache is never read\n"
    )
    text = bm.bundle(["app/queries.py"], {"HIR-1"}, memory=mem)
    assert "a loop runs a query per row" in text
    assert "HIR-1:" not in text and "hir-1-" not in text and "| HIR-1 |" not in text
    assert "HIR-12: the cache is never read" in text
    assert bm.bundle(["app/queries.py"], memory=mem).count("HIR-1:") == 1


# --- HIR-1218: fired/accepted counters and demoted rules --------------------------------


def test_demoted_rules_are_excluded_from_match(tmp_path):
    mem = tmp_path / "bug-memory"
    (mem / "cases").mkdir(parents=True)
    (mem / "playbook" / "by-area").mkdir(parents=True)
    (mem / "playbook" / "by-category").mkdir(parents=True)
    (mem / "INDEX.md").write_text("| Case |\n| HIR-1 |\n")
    (mem / "cases" / "2026-12-01-hir-1-x.md").write_text(
        "---\nid: HIR-1\narea: search\ncategory: noisy\nfiles: [app/queries.py]\n---\n# HIR-1\n"
    )
    (mem / "playbook" / "by-category" / "noisy.md").write_text(
        "---\ncategory: noisy\ncases: [HIR-1]\nareas: [search]\nfiles: [app/queries.py]\n"
        "fired: 12\naccepted: 1\nescaped: 0\nstatus: demoted\n---\n## Signals\n- noisy signal\n"
    )
    (mem / "playbook" / "by-area" / "search.md").write_text(
        "---\narea: search\nstatus: demoted\n---\narea note\n"
    )
    found = bm.match(["app/queries.py"], memory=mem)
    assert ids(found) == ["HIR-1"]
    assert found["sections"] == []
    # Also excluded when pinned via exclude:
    assert bm.match(["app/queries.py"], {"HIR-1"}, memory=mem)["sections"] == []


def test_update_counters_counts_fired_accepted_and_demotes_at_threshold(tmp_path):
    mem = tmp_path / "bug-memory"
    (mem / "playbook" / "by-category").mkdir(parents=True)
    noisy = mem / "playbook" / "by-category" / "noisy.md"
    noisy.write_text(
        "---\ncategory: noisy\ncases: [HIR-1]\nareas: [search]\nfiles: [app/queries.py]\n"
        "fired: 0\naccepted: 0\nescaped: 2\n---\n## Signals\n- keep this exact body\n"
    )
    helpful = mem / "playbook" / "by-category" / "helpful.md"
    helpful.write_text(
        "---\ncategory: helpful\ncases: [HIR-2]\nareas: [search]\nfiles: [app/queries.py]\n"
        "fired: 0\naccepted: 0\nescaped: 0\n---\n## Signals\n- keep helpful body\n"
    )
    # 10 PRs load noisy (only 1 accepted); 5 PRs load helpful (2 accepted -> 40%, not demoted).
    records = []
    for pr in range(1, 11):
        records.append(
            {
                "pr": pr,
                "round": 1,
                "role": "reviewer",
                "verdict": "sent_back",
                "source": "reviewer",
                "bug_memory": {
                    "loaded": [
                        "by-category/noisy",
                        *(["bug-memory/playbook/by-category/helpful.md"] if pr <= 5 else []),
                    ],
                    "used": ["by-category/noisy", *(["by-category/helpful"] if pr <= 2 else [])],
                },
            }
        )
        # Duplicate GitHub record must not double-count.
        records.append(
            {
                "pr": pr,
                "round": 1,
                "role": "reviewer",
                "verdict": "sent_back",
                "source": "github",
                "bug_memory": {"loaded": ["by-category/noisy"], "used": []},
            }
        )
    records.append(
        {
            "pr": 1,
            "round": 2,
            "role": "reviewer",
            "verdict": "pass",
            "source": "reviewer",
            "previous_findings": [{"round": 1, "claim": "fix", "outcome": "accepted"}],
        }
    )
    records.append(
        {
            "pr": 2,
            "round": 2,
            "role": "reviewer",
            "verdict": "pass",
            "source": "reviewer",
            "previous_findings": [{"round": 1, "claim": "fix2", "outcome": "accepted"}],
        }
    )
    # Wait: pr 1 and pr 2 both used noisy and helpful; pr 1 accepted -> 1 each, pr 2 accepted -> 2 each.
    # For noisy: fired=10, accepted=2 -> 20% (not < 20%); add pr 11 loading noisy without acceptance!
    records.append(
        {
            "pr": 11,
            "round": 1,
            "role": "reviewer",
            "verdict": "pass",
            "source": "reviewer",
            "bug_memory": {"loaded": ["by-category/noisy"], "used": []},
        }
    )
    changes = bm.update_counters(records, memory=mem, write=True)
    by_rule = {c["rule"]: c for c in changes}
    assert by_rule["by-category/noisy"]["fired"] == 11
    assert by_rule["by-category/noisy"]["accepted"] == 2
    assert by_rule["by-category/noisy"]["demoted"] is True
    assert by_rule["by-category/helpful"]["fired"] == 5
    assert by_rule["by-category/helpful"]["accepted"] == 2
    assert by_rule["by-category/helpful"]["demoted"] is False

    noisy_text = noisy.read_text()
    assert "fired: 11" in noisy_text
    assert "accepted: 2" in noisy_text
    assert "escaped: 2" in noisy_text
    assert "status: demoted" in noisy_text
    assert "## Signals\n- keep this exact body\n" in noisy_text
    assert "status: demoted" not in helpful.read_text()


def test_update_counters_cli_reads_runs_dir(tmp_path, capsys):
    import json

    mem = tmp_path / "bug-memory"
    (mem / "playbook" / "by-category").mkdir(parents=True)
    rule = mem / "playbook" / "by-category" / "x.md"
    rule.write_text("---\ncategory: x\nfired: 0\naccepted: 0\n---\nbody\n")
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "r1.json").write_text(
        json.dumps(
            {
                "pr": 1,
                "round": 1,
                "role": "reviewer",
                "verdict": "pass",
                "source": "reviewer",
                "bug_memory": {"loaded": ["by-category/x"], "used": []},
            }
        )
    )
    assert (
        bm.main(["update-counters", "--runs-dir", str(runs), "--memory", str(mem), "--write"]) == 0
    )
    assert "by-category/x: fired=1 accepted=0" in capsys.readouterr().out
    assert "fired: 1" in rule.read_text()


def test_count_rule_usage_deduplicates_per_pr_round_and_accepted_findings():
    records = [
        {
            "pr": 100,
            "round": 1,
            "role": "reviewer",
            "verdict": "sent_back",
            "source": "reviewer",
            "bug_memory": {"loaded": ["by-category/x"], "used": ["by-category/x"]},
        },
        {
            # Duplicate reviewer record for same (pr, round) must not double-count fired
            "pr": 100,
            "round": 1,
            "role": "reviewer",
            "verdict": "pass",
            "source": "reviewer",
            "bug_memory": {"loaded": ["by-category/x"], "used": ["by-category/x"]},
        },
        {
            # Github record with mismatched verdict must not double-count fired
            "pr": 100,
            "round": 1,
            "role": "reviewer",
            "verdict": "needs_chandler",
            "source": "github",
            "bug_memory": {"loaded": ["by-category/x"], "used": []},
        },
        {
            # Multiple accepted findings on same (pr, prev_round) count at most 1 accepted
            "pr": 100,
            "round": 2,
            "role": "reviewer",
            "verdict": "pass",
            "source": "reviewer",
            "previous_findings": [
                {"round": 1, "claim": "a", "outcome": "accepted"},
                {"round": 1, "claim": "b", "outcome": "accepted"},
                {"round": 1, "claim": "c", "outcome": "accepted"},
            ],
        },
        {
            # Duplicate round 2 record must not double-count accepted
            "pr": 100,
            "round": 2,
            "role": "bug_hunter",
            "verdict": "pass",
            "source": "reviewer",
            "previous_findings": [
                {"round": 1, "claim": "a", "outcome": "accepted"},
            ],
        },
    ]
    assert bm.count_rule_usage(records) == {"by-category/x": {"fired": 1, "accepted": 1}}


def test_update_counters_zero_fired_guard_rule_key_and_front_matter(tmp_path):
    assert bm._rule_key("by-category/") is None
    assert bm._rule_key("by-area/") is None
    assert bm._rule_key("by-category/foo/") == "by-category/foo"
    assert bm._rule_key("BY-CATEGORY/Foo.md") == "by-category/foo"

    block = "---\ncategory: x\nnotes: |\n  fired: 0\n  other: 1\n---\nbody\n"
    updated = bm._update_front_matter(block, {"fired": "5"})
    assert "notes: |\n  fired: 0\n  other: 1\nfired: 5\n" in updated

    crlf = "---\r\ncategory: x\r\nfired: 0\r\n---\r\nbody\r\n"
    assert (
        bm._update_front_matter(crlf, {"fired": "2"})
        == "---\r\ncategory: x\r\nfired: 2\r\n---\r\nbody\r\n"
    )

    mem = tmp_path / "bug-memory"
    (mem / "playbook" / "by-category").mkdir(parents=True)
    rule = mem / "playbook" / "by-category" / "x.md"
    rule.write_text("---\ncategory: x\nfired: 0\naccepted: 0\n---\nbody\n")
    records = [
        {
            "pr": 1,
            "round": 1,
            "role": "reviewer",
            "verdict": "sent_back",
            "source": "reviewer",
            "bug_memory": {"loaded": [], "used": ["by-category/x"]},
        },
        {
            "pr": 1,
            "round": 2,
            "role": "reviewer",
            "verdict": "pass",
            "source": "reviewer",
            "previous_findings": [{"round": 1, "claim": "f", "outcome": "accepted"}],
        },
    ]
    changes = bm.update_counters(records, memory=mem, write=True, min_fired=0)
    assert changes[0]["fired"] == 0 and changes[0]["accepted"] == 1
    assert changes[0]["demoted"] is False


def test_stale_github_bug_memory_ignored_when_reviewer_has_explicit_bug_memory():
    records = [
        {
            "pr": 955,
            "round": 4,
            "role": "reviewer",
            "verdict": "needs_chandler",
            "source": "reviewer",
            "bug_memory": {"loaded": [], "used": []},
        },
        {
            "pr": 955,
            "round": 4,
            "role": "reviewer",
            "verdict": "pass",
            "source": "github",
            "bug_memory": {"loaded": ["by-category/ghost"], "used": ["by-category/ghost"]},
        },
        {
            "pr": 945,
            "round": 3,
            "role": "reviewer",
            "verdict": "pass",
            "source": "reviewer",
            "bug_memory": None,
        },
        {
            "pr": 945,
            "round": 3,
            "role": "reviewer",
            "verdict": "sent_back",
            "source": "github",
            "bug_memory": {"loaded": ["by-category/kept"], "used": []},
        },
    ]
    assert bm.count_rule_usage(records) == {"by-category/kept": {"fired": 1, "accepted": 0}}
