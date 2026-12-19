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
